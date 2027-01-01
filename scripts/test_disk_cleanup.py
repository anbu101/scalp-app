#!/usr/bin/env python3
# scripts/test_disk_cleanup.py — ── DISK_HYGIENE_20261212 ── (TD-206, DEF-163) TC-DISK-0001…0008 · MUT_TMP_EXITS_20261228: TC-DISK-0010
#
# scripts/disk_cleanup.py takes back what the project leaves on the disk, and
# only that; scripts/run_suites.py gives every suite a TMPDIR of its own and
# sweeps stale leftovers before a run.
#
#   python3 scripts/test_disk_cleanup.py
import contextlib
import io
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import disk_cleanup as dc      # noqa: E402
import run_suites as rs        # noqa: E402

FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:400]}")


def touch(path: Path, age_h=0.0, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    t = time.time() - age_h * 3600
    os.utime(path, (t, t))
    os.utime(path.parent, (t, t))
    return path


ROOT = Path(tempfile.mkdtemp(prefix="disk_cleanup_test_"))
repo = ROOT / "repo"
(repo / "backend" / "app" / "x").mkdir(parents=True)
(repo / "scripts").mkdir()
(repo / "backend" / "app" / "x" / "test_x.py").write_text(
    'import tempfile\nTMP = tempfile.mkdtemp(prefix="xpack_")\n'
    'fd, p = tempfile.mkstemp(prefix=f"ypack_{d.isoformat()}_", suffix=".db")\n'
    'tempfile.mkstemp(dir=str(path.parent), prefix=path.name)\n'
    'tempfile.mkstemp(dir=str(STATE_DIR), prefix=".ic_split_")\n'
    'tempfile.mkdtemp(prefix="ab")\n')
(repo / "backend" / "app" / "x" / "old.py.bak-OLD_20261001").write_text('tempfile.mkdtemp(prefix="stale_only_")\n')

print("TC-DISK-0001 — the temp-name prefixes come from the repo's own sources")
pf = dc.repo_prefixes(str(repo))
check("TC-DISK-0001", "mkdtemp prefix read", "xpack_" in pf, pf)
check("TC-DISK-0001", "f-string mkstemp prefix gives its literal head", "ypack_" in pf, pf)
check("TC-DISK-0001", "a dynamic prefix (path.name) is not a prefix", not any(p.startswith("path") for p in pf), pf)
check("TC-DISK-0001", "atomic-write names (.ic_split_) and 2-letter prefixes are left out",
      ".ic_split_" not in pf and "ab" not in pf, pf)
check("TC-DISK-0001", "a .bak- copy is not read", "stale_only_" not in pf, pf)
check("TC-DISK-0001", "the fixed prefixes are there", {"scalp-test-home-", "run_suites_home_", "parity_"} <= set(pf), pf)

print("TC-DISK-0002 — stale leftovers: known prefixes, and anonymous tmpXXXXXXXX folders with a pack")
tmp = ROOT / "tmp"
stale_known = touch(tmp / "xpack_abc123" / "bt.db", 30)
fresh_known = touch(tmp / "xpack_fresh1" / "bt.db", 1)
stale_file = touch(tmp / "ypack_2026-12-11_q1w2e3.db", 30)
stranger = touch(tmp / "com.apple.thing" / "data.db", 300)
anon_pack = touch(tmp / "tmpa1b2c3d4" / "bt.db", 30)
anon_code = touch(tmp / "tmpz9y8x7w6" / "run.py", 30)
anon_json = touch(tmp / "tmpq2w3e4r5" / "only.json", 30)
shell_tmp = touch(tmp / "tmp.AbCdEfGhIj" / "bt.db", 30)
touch(tmp / "xpack_mixed" / "old.db", 30)
mixed_new = touch(tmp / "xpack_mixed" / "new.db", 0.5)        # a run still writing into an old folder
got = {os.path.basename(p) for p, _ in dc.temp_leftovers(str(tmp), pf, age_hours=24)}
check("TC-DISK-0002", "stale known-prefix folder listed", "xpack_abc123" in got, got)
check("TC-DISK-0002", "stale known-prefix file (a pack) listed", "ypack_2026-12-11_q1w2e3.db" in got, got)
check("TC-DISK-0002", "fresh known-prefix folder kept", "xpack_fresh1" not in got, got)
check("TC-DISK-0002", "a folder with a fresh file inside is kept", "xpack_mixed" not in got, got)
check("TC-DISK-0002", "another program's folder kept", "com.apple.thing" not in got, got)
check("TC-DISK-0002", "anonymous Python tmp folder holding only a pack listed", "tmpa1b2c3d4" in got, got)
check("TC-DISK-0002", "anonymous folder holding code kept", "tmpz9y8x7w6" not in got, got)
check("TC-DISK-0002", "anonymous folder with no SQLite file kept", "tmpq2w3e4r5" not in got, got)
check("TC-DISK-0002", "a shell mktemp folder (tmp.XXXX) kept", "tmp.AbCdEfGhIj" not in got, got)
check("TC-DISK-0002", "nothing else", got <= {"xpack_abc123", "ypack_2026-12-11_q1w2e3.db", "tmpa1b2c3d4"}, got)

print("TC-DISK-0003 — sweep_temp: dry run removes nothing, a real one removes exactly the listed items")
n, mb = dc.sweep_temp(str(repo), str(tmp), 24, dry_run=True)
check("TC-DISK-0003", "dry run counts 3 and keeps all", n == 3 and stale_known.exists() and stale_file.exists(), (n, mb))
n, mb = dc.sweep_temp(str(repo), str(tmp), 24, dry_run=False)
check("TC-DISK-0003", "3 removed", n == 3, (n, mb))
check("TC-DISK-0003", "stale ones gone", not stale_known.exists() and not stale_file.exists() and not anon_pack.exists())
check("TC-DISK-0003", "the rest untouched", fresh_known.exists() and stranger.exists() and anon_code.exists()
      and anon_json.exists() and shell_tmp.exists() and mixed_new.exists())
check("TC-DISK-0003", "a missing temp folder is no error", dc.sweep_temp(str(repo), str(ROOT / "none"), 24) == (0, 0.0))

print("TC-DISK-0004 — apply-script backups older than N days, never under node_modules / target / venv")
old_bak = touch(repo / "backend" / "app" / "a.py.bak-X_20261001", 40 * 24)
new_bak = touch(repo / "backend" / "app" / "b.py.bak-Y_20261210", 2 * 24)
old_tmp = touch(repo / "frontend" / "c.jsx.tmp-X_20261001", 40 * 24)
nm_bak = touch(repo / "frontend" / "node_modules" / "m" / "z.js.bak-X_20261001", 40 * 24)
tgt_bak = touch(repo / "desktop" / "src-tauri" / "target" / "q.bak-X_20261001", 40 * 24)
plain = touch(repo / "backend" / "app" / "plain.py", 400 * 24)
got = {os.path.relpath(p, repo) for p, _ in dc.backups(str(repo), days=30)}
check("TC-DISK-0004", "old .bak- and .tmp- listed", {"backend/app/a.py.bak-X_20261001", "frontend/c.jsx.tmp-X_20261001"} == got, got)
check("TC-DISK-0004", "recent backup kept", "backend/app/b.py.bak-Y_20261210" not in got)
check("TC-DISK-0004", "node_modules and target not walked", not any("node_modules" in p or "target" in p for p in got), got)
check("TC-DISK-0004", "a plain source file, however old, is never a backup", "backend/app/plain.py" not in got)

print("TC-DISK-0005 — regenerable build output: only what exists; --build removes it")
(repo / "desktop" / "src-tauri" / "target" / "debug").mkdir(parents=True)
touch(repo / "desktop" / "src-tauri" / "target" / "debug" / "a.o")
(repo / "desktop" / "src-tauri" / "target" / "release" / "deps").mkdir(parents=True)
touch(repo / "desktop" / "src-tauri" / "target" / "release" / "deps" / "lib.rlib")
touch(repo / "backend" / "dist" / "scalp-backend" / "bin")
got = {os.path.relpath(p, repo) for p, _ in dc.build_output(str(repo))}
check("TC-DISK-0005", "lists target/debug and backend/dist, not the compiled crates (release/deps) or missing ones",
      got == {"desktop/src-tauri/target/debug", "backend/dist"}, got)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = dc.main(["--repo", str(repo), "--yes", "--build", "--age-hours", "24"])
check("TC-DISK-0005", "--yes --build removes build output and old backups, keeps the crates",
      rc == 0 and not (repo / "desktop/src-tauri/target/debug").exists() and not (repo / "backend/dist").exists()
      and (repo / "desktop/src-tauri/target/release/deps/lib.rlib").exists() and not old_bak.exists() and not old_tmp.exists()
      and new_bak.exists() and nm_bak.exists() and tgt_bak.exists() and plain.exists(), buf.getvalue()[-600:])

print("TC-DISK-0006 — run_suites gives every suite a TMPDIR inside its throw-away HOME")
home = ROOT / "suite_home"
env = rs.isolate_home(dict(os.environ), str(home))
check("TC-DISK-0006", "TMPDIR, TEMP and TMP point inside the suite's HOME",
      env["TMPDIR"] == env["TEMP"] == env["TMP"] == os.path.join(str(home), "tmp"), env.get("TMPDIR"))
check("TC-DISK-0006", "the folder exists (tempfile needs it)", os.path.isdir(env["TMPDIR"]))
cmd, cwd, env2 = rs.plan(os.path.join(rs.ROOT, "backend", "app", "utils", "test_housekeeping.py"), home=str(ROOT / "h2"))
check("TC-DISK-0006", "plan() carries it to the suite", env2.get("TMPDIR") == os.path.join(str(ROOT / "h2"), "tmp"), env2.get("TMPDIR"))

print("TC-DISK-0007 — the command line: a bare run is a dry run")
old_bak2 = touch(repo / "backend" / "app" / "d.py.bak-X_20261001", 40 * 24)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = dc.main(["--repo", str(repo)])
check("TC-DISK-0007", "exit 0, nothing removed, says how to remove", rc == 0 and old_bak2.exists() and "--yes" in buf.getvalue(),
      buf.getvalue()[-300:])
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = dc.main(["--repo", str(repo), "--report"])
check("TC-DISK-0007", "--report prints sizes and removes nothing", rc == 0 and "MB" in buf.getvalue() and old_bak2.exists())

print("TC-DISK-0008 — run_suites sweeps stale leftovers before a run (disk_cleanup.py --sweep-temp in a child) and never fails on it")
sweep_tmp = ROOT / "sweep_tmp"
stale_home = touch(sweep_tmp / "run_suites_home_old1" / "0" / "x.json", 30)
os.utime(sweep_tmp / "run_suites_home_old1", (time.time() - 30 * 3600,) * 2)     # untouched since the run died
fresh_home = touch(sweep_tmp / "run_suites_home_new1" / "0" / "x.json", 0.1)
saved_tmpdir = os.environ.get("TMPDIR")
os.environ["TMPDIR"] = str(sweep_tmp)                    # the child's tempfile.gettempdir()
try:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rs.sweep_stale_temp(quiet=False)
finally:
    if saved_tmpdir is None:
        os.environ.pop("TMPDIR", None)
    else:
        os.environ["TMPDIR"] = saved_tmpdir
check("TC-DISK-0008", "a stale leftover of an earlier run is removed", not stale_home.exists(), buf.getvalue())
check("TC-DISK-0008", "a fresh one (a run in progress) is kept", fresh_home.exists())
check("TC-DISK-0008", "the note says what went", "1 stale temp leftover" in buf.getvalue() and "DEF-163" in buf.getvalue(), buf.getvalue())
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rs.sweep_stale_temp(quiet=False)
check("TC-DISK-0008", "nothing stale: no note", buf.getvalue() == "", buf.getvalue())
real_run = rs.subprocess.run
rs.subprocess.run = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rs.sweep_stale_temp(quiet=False)
    check("TC-DISK-0008", "an error in the sweep never stops the test run (a note instead)", "skipped" in buf.getvalue(), buf.getvalue())
except Exception as e:                                       # noqa: BLE001
    check("TC-DISK-0008", "an error in the sweep never stops the test run", False, repr(e))
finally:
    rs.subprocess.run = real_run
src = Path(rs.__file__).read_text()
check("TC-DISK-0008", "main() sweeps before making the suites' HOME",
      src.index("sweep_stale_temp(quiet)") < src.index('tempfile.mkdtemp(prefix="run_suites_home_")'))
check("TC-DISK-0008", "run_suites imports no repo module for it (stdlib only)", "import disk_cleanup" not in src)

print("TC-DISK-0009 — UI-test temp folders: prefix known to the sweep, and the UI server cleans up after itself")
touch(repo / "frontend" / "uitest" / "srv.py", text='import tempfile\nT = tempfile.mkdtemp(prefix="uitest_home_")\n')
touch(repo / "frontend" / "node_modules" / "m" / "x.py", text='tempfile.mkdtemp(prefix="nm_only_")\n')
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

# ── MUT_TMP_EXITS_20261228 ── (DEF-380) TC-DISK-0010
import fcntl as _fc  # noqa: E402
mw = ROOT / "scalp-mutation"
touch(mw / "tmp" / "broker_truth" / "vet_mp_bt_x" / "pack.db", text="x" * 5000)
touch(mw / "tmp" / "broker_truth" / "GTT_KILL_y" / "f", text="x" * 100)
touch(mw / "tmp" / "kill_switch" / "in_use" / "f", text="x" * 100)
touch(mw / "tmp" / "_shared" / "pre_z" / "f", text="x" * 100)
got = {os.path.relpath(p, mw / "tmp"): s for p, s in dc.mutation_tmp(str(mw))}
_h = os.open(str(mw / "tmp" / "kill_switch"), os.O_RDONLY)
_fc.flock(_h, _fc.LOCK_EX | _fc.LOCK_NB)
got2 = sorted(os.path.relpath(p, mw / "tmp") for p, s in dc.mutation_tmp(str(mw)))
os.close(_h)
check("TC-DISK-0010", "the mutation run's temp leftovers are listed with their sizes; with a run on one module, that "
      "module's folder and the shared one are left out; no such folder is an empty list",
      sorted(got) == ["_shared/pre_z", "broker_truth/GTT_KILL_y", "broker_truth/vet_mp_bt_x", "kill_switch/in_use"]
      and got["broker_truth/vet_mp_bt_x"] >= 5000 and got2 == ["broker_truth/GTT_KILL_y", "broker_truth/vet_mp_bt_x"]
      and dc.mutation_tmp(str(ROOT / "nope")) == [], (got, got2))

# ── DISK_SHELLTMP_20261229 ── TC-DISK-0011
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

shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for f in FAILS:
        print("  FAIL", f)
    sys.exit(1)
