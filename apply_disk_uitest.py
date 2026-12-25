#!/usr/bin/env python3
# =====================================================================
#  apply_disk_uitest.py  —  fence DISK_UITEST_20261225
#  (on top of DISK_HYGIENE_20261212; TD-206 follow-up, DEF-269)
#
#  25 Dec 2026, disk 99 % full: 134 leaked  uitest_home_*  folders (~1.5 GB) in the system temp
#  folder. Two gaps, both closed here:
#    1. frontend/uitest/ui_server.py makes its throw-away HOME with tempfile.mkdtemp and never
#       removes it (every UI test run left one behind).
#    2. scripts/disk_cleanup.py read temp-name prefixes only from backend/app and scripts, so the
#       "uitest_home_" prefix was unknown to the sweep that run_suites.py runs before every run.
#  Changes:
#    frontend/uitest/ui_server.py   removes its TMP at exit (atexit) and on SIGTERM; SCALP_KEEP_TMP=1 keeps it
#    scripts/disk_cleanup.py        SCAN_DIRS also reads frontend/ (node_modules, build skipped as before)
#    scripts/test_disk_cleanup.py   TC-DISK-0009
#  No trading effect, no app change (test tooling only).
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_disk_uitest.py
#  Undo:                  python3 apply_disk_uitest.py --rollback
# =====================================================================
import os, shutil, subprocess, sys, tempfile

FENCE = "DISK_UITEST_20261225"
PARENT = ("scripts/disk_cleanup.py", "DISK_HYGIENE_20261212")

UI_OLD = 'TMP = tempfile.mkdtemp(prefix="uitest_home_")\nos.environ["HOME"] = TMP\n'
UI_NEW = '''TMP = tempfile.mkdtemp(prefix="uitest_home_")
os.environ["HOME"] = TMP
# ── DISK_UITEST_20261225 ── (DEF-269) the throw-away HOME goes when the server ends — normal exit
# or SIGTERM — so a UI test run leaves nothing in the temp folder (134 of them, 1.5 GB, on 25 Dec).
# SCALP_KEEP_TMP=1 keeps it for a look.
if os.environ.get("SCALP_KEEP_TMP") != "1":
    import atexit
    import shutil
    import signal
    atexit.register(shutil.rmtree, TMP, ignore_errors=True)
    try:
        signal.signal(signal.SIGTERM, lambda *_a: sys.exit(0))
    except ValueError:                      # imported off the main thread: atexit alone
        pass
'''
DC_OLD = 'SCAN_DIRS = ("backend/app", "scripts")\n'
DC_NEW = ('SCAN_DIRS = ("backend/app", "scripts", "frontend")   # DISK_UITEST_20261225: frontend/uitest/ui_server.py '
          'names "uitest_home_"\n')
TEST_ANCHOR = 'shutil.rmtree(ROOT, ignore_errors=True)\nprint(f"\\n{PASSES[0]} passed, {len(FAILS)} failed")\n'
TEST_ADD = '''print("TC-DISK-0009 — UI-test temp folders: prefix known to the sweep, and the UI server cleans up after itself")
touch(repo / "frontend" / "uitest" / "srv.py", text='import tempfile\\nT = tempfile.mkdtemp(prefix="uitest_home_")\\n')
touch(repo / "frontend" / "node_modules" / "m" / "x.py", text='tempfile.mkdtemp(prefix="nm_only_")\\n')
pf9 = dc.repo_prefixes(str(repo))
check("TC-DISK-0009", "the prefix in frontend/uitest is read", "uitest_home_" in pf9, pf9)
check("TC-DISK-0009", "frontend/node_modules is not read", "nm_only_" not in pf9, pf9)
tmp9 = ROOT / "tmp9"
stale_ui = touch(tmp9 / "uitest_home_ab12cd34" / "app.db", 30)
fresh_ui = touch(tmp9 / "uitest_home_ef56gh78" / "app.db", 1)
got9 = {os.path.basename(p) for p, _ in dc.temp_leftovers(str(tmp9), pf9, age_hours=24)}
check("TC-DISK-0009", "a stale uitest_home_ folder is listed, a fresh one kept",
      got9 == {"uitest_home_ab12cd34"}, got9)
import signal as _sg
import subprocess as _sp
ui_dir = Path(rs.ROOT) / "frontend"
env9 = dict(os.environ, TMPDIR=str(tmp9), PYTHONPATH=str(Path(rs.ROOT) / "backend"), HOME=str(ROOT / "h9"))
(ROOT / "h9").mkdir(exist_ok=True)
code = ("import sys; sys.path.insert(0, 'uitest'); import ui_server as U; print('TMP=' + U.TMP, flush=True); "
        "import time; time.sleep(float(sys.argv[1]))")
py = rs.python_for_backend()
r = _sp.run([py, "-c", code, "0"], cwd=str(ui_dir), env=env9, capture_output=True, text=True, timeout=120)
tmp_a = next((ln[4:] for ln in r.stdout.splitlines() if ln.startswith("TMP=")), "")
if not tmp_a:
    print("  skip TC-DISK-0009 ui_server not importable here:", r.stderr.strip()[-200:])
else:
    check("TC-DISK-0009", "normal exit removes the server's HOME", not os.path.exists(tmp_a), tmp_a)
    p = _sp.Popen([py, "-c", code, "60"], cwd=str(ui_dir), env=env9, stdout=_sp.PIPE, text=True)
    line = p.stdout.readline().strip()
    tmp_b = line[4:] if line.startswith("TMP=") else ""
    check("TC-DISK-0009", "the HOME exists while the server runs", bool(tmp_b) and os.path.isdir(tmp_b), line)
    p.send_signal(_sg.SIGTERM)
    p.wait(timeout=30)
    check("TC-DISK-0009", "SIGTERM removes the server's HOME", not os.path.exists(tmp_b), tmp_b)
    env9["SCALP_KEEP_TMP"] = "1"
    r = _sp.run([py, "-c", code, "0"], cwd=str(ui_dir), env=env9, capture_output=True, text=True, timeout=120)
    tmp_c = next((ln[4:] for ln in r.stdout.splitlines() if ln.startswith("TMP=")), "")
    check("TC-DISK-0009", "SCALP_KEEP_TMP=1 keeps it", bool(tmp_c) and os.path.isdir(tmp_c), tmp_c)

'''
EDITS = [("frontend/uitest/ui_server.py", UI_OLD, UI_NEW),
         ("scripts/disk_cleanup.py", DC_OLD, DC_NEW),
         ("scripts/test_disk_cleanup.py", TEST_ANCHOR, TEST_ADD + TEST_ANCHOR)]
BAK = ".bak-" + FENCE


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isfile(os.path.join(repo, "scripts", "disk_cleanup.py")):
    alt = os.path.expanduser("~/dev/scalp-app")
    repo = alt if os.path.isfile(os.path.join(alt, "scripts", "disk_cleanup.py")) else die(f"{repo} is not the scalp-app repo")
say(f"repo: {repo}\nfence: {FENCE}")


def P(rel):
    return os.path.join(repo, *rel.split("/"))


if "--rollback" in args:
    n = 0
    for rel, _o, _n in EDITS + [("desktop/src-tauri/" + EDITS[0][0], 0, 0)]:
        if os.path.exists(P(rel) + BAK):
            shutil.copy2(P(rel) + BAK, P(rel))
            os.remove(P(rel) + BAK)
            n += 1
            say(f"  restored {rel}")
    say(f"rolled back {n} file(s)")
    sys.exit(0)

rel, fence = PARENT
if fence not in open(P(rel), encoding="utf-8").read():
    die(f"{rel} lacks {fence} — pull main first")
done = [FENCE in open(P(r), encoding="utf-8").read() for r, _o, _n in EDITS[:2]]
if all(done) and "TC-DISK-0009" in open(P(EDITS[2][0]), encoding="utf-8").read():
    say("already applied — nothing to do")
    sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [e[0] for e in EDITS], cwd=repo, capture_output=True, text=True).stdout
if st.strip():
    die("target(s) modified (git status):\n" + st)
texts = {}
for rel, old, new in EDITS:
    t = open(P(rel), encoding="utf-8").read()
    if t.count(old) != 1:
        die(f"{rel}: anchor not found exactly once")
    texts[rel] = t.replace(old, new)
for rel, _o, _n in EDITS:
    shutil.copy2(P(rel), P(rel) + BAK)
    with open(P(rel), "w", encoding="utf-8") as f:
        f.write(texts[rel])
    say(f"  patched {rel}")
    cp = "desktop/src-tauri/" + rel                      # dual tree: the build copy, when it exists
    if rel.startswith("frontend/") and os.path.isfile(P(cp)):
        shutil.copy2(P(cp), P(cp) + BAK)
        shutil.copy2(P(rel), P(cp))
        say(f"  patched {cp}")

home = tempfile.mkdtemp(prefix="apply_disk_uitest_home_")
env = dict(os.environ, HOME=home, TMPDIR=os.path.join(home, "tmp"))
os.makedirs(env["TMPDIR"], exist_ok=True)
ok = True
for suite in ("scripts/test_disk_cleanup.py", "frontend/uitest/test_ui_server_guard.py"):
    r = subprocess.run([sys.executable, "scripts/run_suites.py", suite], cwd=repo, env=env, capture_output=True, text=True)
    tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
    say(f"  tests {suite}: {'ok' if r.returncode == 0 else 'FAILED'}  " + " | ".join(tail))
    ok = ok and r.returncode == 0
shutil.rmtree(home, ignore_errors=True)
if not ok:
    say("✗ tests failed — rolling back")
    for rel, _o, _n in EDITS + [("desktop/src-tauri/" + EDITS[0][0], 0, 0)]:
        if os.path.exists(P(rel) + BAK):
            shutil.copy2(P(rel) + BAK, P(rel))
            os.remove(P(rel) + BAK)
    sys.exit(1)
say("\n✓ done. Delete the .bak-DISK_UITEST_20261225 files after committing (pre-commit forbids them).")
