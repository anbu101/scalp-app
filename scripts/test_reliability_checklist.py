#!/usr/bin/env python3
# scripts/test_reliability_checklist.py — ── RELIABILITY_GATE_20261118 ── (TD-048, TD-049) TC-GATE-0001…0040
#                                     ── ISOLATED_HOME_20261122 ── (DEF-094) TC-GATE-0055…0056
#                                     ── VET_MODE_FOLLOW_20261125 ── (DEF-102) TC-GATE-0059…0061
#                                     ── HOOK_NO_ADD_20261126 ── (DEF-060) TC-GATE-0062…0064; 0038/0040 count 17 items
#                                     ── PYTEST_FALLBACK_20261126 ── (DEF-098) TC-GATE-0057…0058 (CL-18); 0038/0040 count 18 items
#                                     ── FLEET_MONITOR_FIX_20261127 ── (DEF-109) TC-GATE-0065…0067 (CL-19); 0038/0040 count 19 items
#                                     ── MONITOR_DEPLOY_FILES_20261127 ── (DEF-110) TC-GATE-0068…0071 (CL-20); 0038/0040 count 20 items
#                                     ── RELEASE_STAMP_GUARD_20261127 ── (DEF-112) TC-GATE-0072…0076 (CL-21, retired release script); 0038/0040 count 21 items
#                                     ── TEST_HOME_GUARD_20261127 ── (DEF-113) TC-GATE-0077…0079 (CL-22); 0038/0040 count 22 items
#                                     ── TRACK_BT_TOOLS_20261206 ── (DEF-135) TC-GATE-0082…0085 (CL-23); 0038/0040 count 23 items
#                                     ── VPS_LINUX_SIGN_20261208 ── (DEF-140) TC-GATE-0086…0088 (CL-24); 0038/0040 count 24 items
#                                     ── DEPLOY_TAG_GUARD_20261216 ── (DEF-185) TC-GATE-0089…0091 (CL-25); 0038/0040 count 25 items
#                                     ── OPEN_GUARD_20261217 ── (DEF-194) TC-GATE-0095…0098 (CL-27); 0038/0040 count 27 items
#                                     ── EXEC_PUBLIC_ONLY_20261217 ── (DEF-207) TC-GATE-0099…0104 (CL-28); 0038/0040 count 28 items
#                                     ── FLEET_BOOK_GUARD_20261218 ── (DEF-222) TC-GATE-0105…0108 (CL-29); 0038/0040 count 29 items
#                                     ── VET_TMP_TESTS_20261226 ── (DEF-303) TC-GATE-0109…0110 (CL-30)
#                                     ── OFF_REST_20261228 ── (DEF-391) TC-GATE-0111…0112 (CL-31)
#                                     ── OWN_STOP_20270102 ── (DEF-468) TC-GATE-0113…0114 (CL-32); 0038/0040 count 32 items
#                                     ── TWICE_NAMED_20270102 ── (TD-459) TC-GATE-0115…0118 (CL-33); 0038/0040 take any number of items
#
# Checks of the diff-triggered checklist (scripts/checklist/items.py) and the commit gate
# (scripts/hooks/reliability_checklist.py) in throw-away git repos — never this repo's index.
#   python3 scripts/test_reliability_checklist.py      (stdlib; exit 1 on a failure)
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "scripts", "hooks", "reliability_checklist.py")
ITEMS = os.path.join(ROOT, "scripts", "checklist", "items.py")
F = 0
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
ENV.pop("SCALP_GATE", None)
STUB_SUITES = ("import sys\nsrc = open(sys.argv[1]).read()\n"
               "if 'NOTRUN' in src: print('0 passed, 0 failed, 1 not runnable here'); sys.exit(0)\n"
               "sys.exit(1 if 'FAILME' in src else 0)\n")


def chk(tc, msg, ok, info=""):
    global F
    print(("  ok   " if ok else "  FAIL ") + f"{tc} {msg}" + ("" if ok else f"  -> {str(info)[:600]}"))
    F += 0 if ok else 1


def git(d, *a):
    r = subprocess.run(["git", *a], cwd=d, env=ENV, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def put(d, rel, text):
    p = os.path.join(d, rel)
    os.makedirs(os.path.dirname(p) or d, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def repo(mode="observe", items_src=None):
    d = tempfile.mkdtemp(prefix="gate_")
    git(d, "init", "-q", "-b", "main")
    put(d, "scripts/hooks/reliability_checklist.py", open(GATE, encoding="utf-8").read())
    put(d, "scripts/checklist/items.py", items_src or open(ITEMS, encoding="utf-8").read())
    put(d, "scripts/checklist/MODE", mode + "\n")
    put(d, "scripts/run_suites.py", STUB_SUITES)
    for s in ("backend/app/engine/test_fleet_live.py", "backend/app/engine/test_fleet_adversarial.py",
              "backend/app/engine/test_safety_layers.py", "backend/app/execution/test_broker_truth.py"):
        put(d, s, "# suite\n")
    put(d, "backend/app/api_server.py", "import os\napp = FastAPI()\napp.include_router(r)\n")
    put(d, "backend/app/engine/ic/ic_engine.py", "x = 1\n")
    put(d, "frontend/src/pages/Backtest.jsx",
        "const [a, setA] = useState(1);\nconst buildConfig = useCallback((sid) => {\n  return {a};\n}, [a]);\n")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "base")
    return d


def commit(d, msg="change", env=None):
    """Run the hook the way git does (commit-msg with the message file), then commit if it passed."""
    mp = os.path.join(d, ".git", "COMMIT_EDITMSG")
    put(d, ".git/COMMIT_EDITMSG", msg + "\n")
    r = subprocess.run([sys.executable, "scripts/hooks/reliability_checklist.py", mp], cwd=d,
                       env=dict(ENV, SCALP_SUITE_PYTHON=sys.executable, **(env or {})), capture_output=True, text=True)
    out = r.stdout + r.stderr
    final = open(mp, encoding="utf-8").read()
    if r.returncode == 0:
        git(d, "commit", "-q", "--no-verify", "-F", mp)
    return r.returncode, out, final


def stamp(final):
    return [ln for ln in final.splitlines() if ln.startswith("Checklist: ")]


def one(d, rel, text, msg="change", env=None):
    put(d, rel, text)
    git(d, "add", "-A")
    return commit(d, msg, env)


def status_of(final, cid):
    s = stamp(final)
    for part in (s[0].split(" · ") if s else []):
        if part.startswith(cid + " "):
            return part.split(" ", 1)[1]
    return None


# ── items: trigger + check, positive and negative ───────────────────
d = repo()
rc, out, fin = one(d, "backend/app/config/creds.py", 'API_KEY = "a1b2c3d4e5f6g7h8i9j0"\n')
chk("TC-GATE-0001", "CL-01: a 20-char literal assigned to API_KEY fails", status_of(fin, "CL-01") == "fail", fin)
rc, out, fin = one(d, "backend/app/config/creds2.py", 'api_secret = os.environ["KITE_SECRET"]\nPASSWORD = "never-leaves-this"\n')
chk("TC-GATE-0002", "CL-01: env lookups and hyphenated fixture words do not trigger", status_of(fin, "CL-01") is None, fin)
rc, out, fin = one(d, "backend/app/engine/vet/vet_monitor.py", "pos = self.kite.positions()\n")
chk("TC-GATE-0003", "CL-02: a direct .positions() read in engine code fails",
    status_of(fin, "CL-02") == "fail" and "broker_truth" in out, out)
rc, out, fin = one(d, "backend/app/execution/broker_truth.py", "p = kite.positions()\n")
chk("TC-GATE-0004", "CL-02: broker_truth.py itself is exempt", status_of(fin, "CL-02") is None, fin)
rc, out, fin = one(d, "frontend/src/pages/Backtest.jsx",
                   "const [a, setA] = useState(1);\nconst [b, setB] = useState(2);\n"
                   "const buildConfig = useCallback((sid) => {\n  return {a, b};\n}, [a]);\n")
chk("TC-GATE-0005", "CL-03: new state read by buildConfig but missing from deps fails",
    status_of(fin, "CL-03") == "fail" and "'b'" in out, out)
rc, out, fin = one(d, "frontend/src/pages/Backtest.jsx",
                   "const [a, setA] = useState(1);\nconst [b, setB] = useState(2);\nconst [c, setC] = useState(3);\n"
                   "const buildConfig = useCallback((sid) => {\n  return {a, b, c};\n}, [a, b, c]);\n")
chk("TC-GATE-0006", "CL-03: new state in the dep array passes", status_of(fin, "CL-03") == "pass", fin)
rc, out, fin = one(d, "backend/app/api_server.py",
                   "import os\napp = FastAPI()\napp.include_router(r)\nprint('x')\nrepair_corpus()\n")
chk("TC-GATE-0007", "CL-04: a new module-level call in api_server.py fails (print is fine)",
    status_of(fin, "CL-04") == "fail" and "repair_corpus" in out and "print" not in out.split("CL-04", 1)[1][:200], out)
rc, out, fin = one(d, "backend/app/api_server.py",
                   "import os\napp = FastAPI()\napp.include_router(r)\nprint('x')\nrepair_corpus()\n"
                   "app.include_router(r2)\nrouter = APIRouter()\nthreading.Thread(target=f).start()\n")
chk("TC-GATE-0008", "CL-04: routers, constructors and a thread start pass (old call not re-flagged)",
    status_of(fin, "CL-04") == "pass", out)
rc, out, fin = one(d, "backend/app/jobs/new_job.py", "s = BackgroundScheduler()\n")
chk("TC-GATE-0009", "CL-05: a new scheduler outside api_server.py fails", status_of(fin, "CL-05") == "fail", fin)
rc, out, fin = one(d, "backend/app/engine/tma2/tma2_mon.py", "notify_critical({'x': 1})\n")
chk("TC-GATE-0010", "CL-06: an added notify_critical( needs an ack", status_of(fin, "CL-06") == "needs-ack", fin)
rc, out, fin = one(d, "backend/app/engine/ic/ic_engine.py", "x = 2\n")
chk("TC-GATE-0011", "CL-07: an Icarus engine change runs the fleet suites (pass)", status_of(fin, "CL-07") == "pass", fin)
put(d, "backend/app/engine/test_fleet_live.py", "# FAILME\n")
rc, out, fin = one(d, "backend/app/engine/ic/ic_engine.py", "x = 3\n")
chk("TC-GATE-0012", "CL-07: a failing fleet suite fails the item and names the suite",
    status_of(fin, "CL-07") == "fail" and "test_fleet_live.py" in out, out)
put(d, "backend/app/engine/test_fleet_live.py", "# NOTRUN\n")
for s in ("test_fleet_adversarial.py", "test_safety_layers.py"):
    put(d, "backend/app/engine/" + s, "# NOTRUN\n")
rc, out, fin = one(d, "backend/app/engine/ic/ic_engine.py", "x = 4\n")
chk("TC-GATE-0013", "CL-07: suites not runnable with this Python -> skipped (not pass)",
    status_of(fin, "CL-07") == "skipped", fin)
rc, out, fin = one(d, "frontend/src/components/Card.jsx", "const s = { maxWidth: 1360, padding: 4 };\n")
chk("TC-GATE-0014", "CL-09: an added size value in frontend/src needs an ack", status_of(fin, "CL-09") == "needs-ack", fin)
put(d, "frontend/uitest/test_card.py", "# bbox check\n")
rc, out, fin = one(d, "frontend/src/components/Card.jsx", "const s = { maxWidth: 2000, padding: 4 };\n")
chk("TC-GATE-0015", "CL-09: a uitest change in the same commit satisfies it", status_of(fin, "CL-09") == "pass", fin)
rc, out, fin = one(d, "backend/app/execution/test_fast.py", "assert elapsed < 0.2, elapsed\n")
chk("TC-GATE-0016", "CL-10: a sub-second timing bound in a test fails", status_of(fin, "CL-10") == "fail", fin)
rc, out, fin = one(d, "apply_thing.py", "FENCE = 'THING_20261118'\nprint('no way back')\n")
chk("TC-GATE-0017", "CL-11: an apply script with no backups / --rollback fails", status_of(fin, "CL-11") == "fail", fin)
rc, out, fin = one(d, "scripts/run_suites.py", STUB_SUITES + "# runs every suite with the caller's HOME\n")
chk("TC-GATE-0055", "CL-15: a suite runner that does not give suites a throw-away HOME fails (DEF-094)",
    status_of(fin, "CL-15") == "fail", fin)
rc, out, fin = one(d, "scripts/run_suites.py", "import os, tempfile\nenv = dict(os.environ)\n"
                   "env['HOME'] = tempfile.mkdtemp()\n" + STUB_SUITES)
chk("TC-GATE-0056", "CL-15: a runner that points HOME at a temp folder passes", status_of(fin, "CL-15") == "pass", fin)
QGAP = "GAP = r\"No module named '([\\w.]+)'\"\n"
rc, out, fin = one(d, "scripts/run_suites.py", STUB_SUITES + "# HOME = tempfile.mkdtemp()\n" + QGAP)
chk("TC-GATE-0057", "CL-18: a runner that reads only \"No module named 'x'\" (not python -m's bare line) fails (DEF-098)",
    status_of(fin, "CL-18") == "fail", fin)
rc, out, fin = one(d, "scripts/run_suites.py", STUB_SUITES + "# HOME = tempfile.mkdtemp()\n" + QGAP
                   + "BARE = r\"python[\\d.]*: No module named ([\\w.]+)\"\n")
chk("TC-GATE-0058", "CL-18: a runner that reads both forms passes", status_of(fin, "CL-18") == "pass", fin)
one(d, "scripts/run_suites.py", STUB_SUITES)
rc, out, fin = one(d, "backend/app/engine/vet/vet_loop_x.py",
                   "def arm(mode):\n    executor = None\n    if mode == 'LIVE':\n"
                   "        executor = get_executor_for_strategy('VET_V1')\n    return executor\n")
chk("TC-GATE-0059", "CL-16: an engine that builds its executor only when the arm-time mode is LIVE fails (DEF-102)",
    status_of(fin, "CL-16") == "fail", fin)
rc, out, fin = one(d, "backend/app/engine/vet/vet_loop_y.py",
                   "def arm(mode):\n    try:\n        executor = get_executor_for_strategy('VET_V1')\n"
                   "    except Exception:\n        executor = None\n    return executor\n")
chk("TC-GATE-0060", "CL-16: an engine that pre-builds its executor whatever the mode passes",
    status_of(fin, "CL-16") == "pass", fin)
rc, out, fin = one(d, "backend/app/engine/bb_options/bb_rt_x.py",
                   "def arm(trade_mode):\n    if trade_mode == 'LIVE':\n"
                   "        executor = get_executor_for_strategy('BB_V1')\n    else:\n"
                   "        executor = get_executor_for_strategy('BB_V1')\n    return executor\n")
chk("TC-GATE-0061", "CL-16: a LIVE branch plus a PAPER pre-build (the BB / HA shape) passes",
    status_of(fin, "CL-16") == "pass", fin)
rc, out, fin = one(d, "scripts/hooks/regen_x.py",
                   "import subprocess\nsubprocess.run(['python3', 'gen.py'])\nsubprocess.run([\"git\", \"add\", \"MAP.md\"])\n")
chk("TC-GATE-0062", "CL-17: a hook script that runs git add fails (DEF-060)", status_of(fin, "CL-17") == "fail", fin)
rc, out, fin = one(d, "scripts/hooks/regen_x.py",
                   "import subprocess, sys\nsubprocess.run(['python3', 'gen.py'])\n"
                   "# never: subprocess.run(['git', 'add', 'MAP.md'])\nprint('refreshed — git add MAP.md and commit again')\n"
                   "sys.exit(1)\n")
chk("TC-GATE-0063", "CL-17: a hook that rewrites, exits 1 and only tells you to git add passes",
    status_of(fin, "CL-17") == "pass", fin)
rc, out, fin = one(d, "scripts/regen_tool.py", "import subprocess\nsubprocess.run(['git', 'add', 'x'])\n")
chk("TC-GATE-0064", "CL-17: a git add outside scripts/hooks/ does not trigger it", status_of(fin, "CL-17") is None, fin)
rc, out, fin = one(d, "ops/deploy-x.command",
                   "set -e\n( crontab -l 2>/dev/null | grep -v 'x-backup' ; \\\n  echo '1 1 * * * b # x-backup' \\\n) | crontab -\n")
chk("TC-GATE-0065", "CL-19: an unguarded `crontab -l | grep -v` in a deploy script fails (DEF-109)",
    status_of(fin, "CL-19") == "fail", fin)
rc, out, fin = one(d, "ops/deploy-x.command",
                   "set -e\n{ { crontab -l 2>/dev/null || true; } | { grep -v 'x-backup' || true; }; \\\n"
                   "  echo '1 1 * * * b # x-backup'; \\\n} | crontab -\n")
chk("TC-GATE-0066", "CL-19: the guarded form passes", status_of(fin, "CL-19") == "pass", fin)
rc, out, fin = one(d, "ops/notes.sh", "echo 'nothing about cron here'\n")
chk("TC-GATE-0067", "CL-19: a script without crontab -l does not trigger it", status_of(fin, "CL-19") is None, fin)
put(d, "monitor_server/deploy-monitor.command", 'FILES="server.py store.py requirements.txt"\n')
git(d, "add", "-A")
git(d, "commit", "-qm", "deploy base", "--no-verify")
rc, out, fin = one(d, "monitor_server/accounts.py", "x = 1\n")
chk("TC-GATE-0068", "CL-20: a new monitor_server module missing from the deploy list fails (DEF-110)",
    status_of(fin, "CL-20") == "fail", fin)
put(d, "monitor_server/deploy-monitor.command", 'FILES="server.py store.py accounts.py requirements.txt"\n')
rc, out, fin = one(d, "monitor_server/relay2.py", "x = 2\n")
chk("TC-GATE-0069", "CL-20: still failing for a module the list does not name (relay2.py), even with the list in the commit",
    status_of(fin, "CL-20") == "fail" and "relay2.py" in out, (fin, out[-300:]))
put(d, "monitor_server/deploy-monitor.command", "FILES=\"$(ls *.py | grep -v '^test_' | tr '\\n' ' ')requirements.txt\"\n")
rc, out, fin = one(d, "monitor_server/relay3.py", "x = 3\n")
chk("TC-GATE-0070", "CL-20: a list built from *.py passes", status_of(fin, "CL-20") == "pass", fin)
rc, out, fin = one(d, "monitor_server/test_relay3.py", "x = 4\n")
chk("TC-GATE-0071", "CL-20: a new test file does not trigger it", status_of(fin, "CL-20") is None, fin)
CONF = '{\n  "productName": "Scalp",\n  "version": "%s",\n  "identifier": "x"\n}\n'
put(d, "desktop/src-tauri/tauri.conf.json", CONF % "1.0.0")
put(d, "backend/app/version_stamp.txt", "1.0.0\n")
git(d, "add", "-A")
git(d, "commit", "-qm", "conf base", "--no-verify")
rc, out, fin = one(d, "desktop/src-tauri/tauri.conf.json", CONF % "1.0.1")
chk("TC-GATE-0072", "CL-21: a version bump without the backend stamp fails (DEF-112)", status_of(fin, "CL-21") == "fail", fin)
put(d, "desktop/src-tauri/tauri.conf.json", CONF % "1.0.2")
rc, out, fin = one(d, "backend/app/version_stamp.txt", "1.0.2\n")
chk("TC-GATE-0073", "CL-21: bump + matching stamp in the same commit passes", status_of(fin, "CL-21") == "pass", fin)
put(d, "desktop/src-tauri/tauri.conf.json", CONF % "1.0.3")
rc, out, fin = one(d, "backend/app/version_stamp.txt", "1.0.9\n")
chk("TC-GATE-0074", "CL-21: a stamp with a different version fails, naming both",
    status_of(fin, "CL-21") == "fail" and "1.0.3" in out and "1.0.9" in out, (fin, out[-300:]))
rc, out, fin = one(d, "desktop/src-tauri/tauri.conf.json", (CONF % "1.0.3").replace('"x"', '"y"'))
chk("TC-GATE-0075", "CL-21: a tauri.conf.json change that leaves the version alone does not trigger it",
    status_of(fin, "CL-21") is None, fin)
_old = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "desktop", "deploy-scalp.command")
_r = subprocess.run(["bash", _old], capture_output=True, text=True, timeout=30)
chk("TC-GATE-0076", "the old desktop/deploy-scalp.command is retired: exits 1 and points to ./deploy-scalp.command (DEF-112)",
    _r.returncode == 1 and "./deploy-scalp.command" in _r.stdout and "retired" in _r.stdout, (_r.returncode, _r.stdout))
APPLY_RUN = ("FENCE = 'X_20261127'\nimport os, subprocess, sys, tempfile\nTESTS = ['app/jobs/test_x.py']\n"
             "# .bak- backups, --rollback\n%s\nfor t in TESTS:\n    subprocess.run([sys.executable, t], env=env)\n")
rc, out, fin = one(d, "apply_home_a.py", APPLY_RUN % "env = dict(os.environ, PYTHONPATH='backend', SCALP_TEST_MODE='1')")
chk("TC-GATE-0077", "CL-22: an apply script that runs its tests with the caller's HOME fails (DEF-113)",
    status_of(fin, "CL-22") == "fail" and "apply_home_a.py" in out, (fin, out[-300:]))
rc, out, fin = one(d, "apply_home_b.py", APPLY_RUN % ("env = dict(os.environ, PYTHONPATH='backend', SCALP_TEST_MODE='1')\n"
                                                      "env['HOME'] = tempfile.mkdtemp(prefix='apply_home_')"))
chk("TC-GATE-0078", "CL-22: an apply script whose tests get HOME = a temp folder passes", status_of(fin, "CL-22") == "pass", fin)
rc, out, fin = one(d, "apply_home_c.py", "FENCE = 'Y_20261127'\n# .bak- backups, --rollback\nprint('no tests')\n")
chk("TC-GATE-0079", "CL-22: an apply script that runs no tests does not trigger it", status_of(fin, "CL-22") is None, fin)
rc, out, fin = one(d, "backend/app/engine/vet/vet_exit.py", "if now_ts > deadline_ts:\n    close_trade(x)\n")
chk("TC-GATE-0018", "CL-08 and CL-12: a ts comparison and a close in engine code need acks",
    status_of(fin, "CL-08") == "needs-ack" and status_of(fin, "CL-12") == "needs-ack", fin)
rc, out, fin = one(d, "backend/app/engine/vet/vet_sig.py", "stop = entry * 1.3\n")
chk("TC-GATE-0019", "CL-13: Velvet stop logic changed with nothing under backtest/vet/ needs an ack",
    status_of(fin, "CL-13") == "needs-ack", fin)
put(d, "backend/app/backtest/vet/runner.py", "stop = 1\n")
rc, out, fin = one(d, "backend/app/engine/vet/vet_sig.py", "stop = entry * 1.4\n")
chk("TC-GATE-0020", "CL-13: the same with a backtest/vet/ change in the commit does not trigger",
    status_of(fin, "CL-13") is None, fin)
rc, out, fin = one(d, "backend/app/engine/tsg/tsg_x.py", "from app.engine.tma2.tma2_state import STATE\n")
chk("TC-GATE-0021", "CL-14: Tigris importing Timberwolf's package needs an ack", status_of(fin, "CL-14") == "needs-ack", fin)
rc, out, fin = one(d, "README.md", "docs only\n")
chk("TC-GATE-0022", "a docs-only commit: 'none triggered'", stamp(fin) == ["Checklist: observe · none triggered"], fin)
shutil.rmtree(d, ignore_errors=True)

# ── modes, acks, valve ───────────────────────────────────────────────
d = repo("observe")
rc, out, fin = one(d, "backend/app/engine/vet/vet_monitor.py", "pos = self.kite.positions()\n")
log = [json.loads(x) for x in open(os.path.join(d, ".git", "scalp-gate.log"))]
chk("TC-GATE-0023", "observe: a failing item does not block; logged as would_block",
    rc == 0 and log[-1]["would_block"] is True and not log[-1].get("blocked"), (rc, log[-1:]))
shutil.rmtree(d, ignore_errors=True)

d = repo("enforce")
put(d, "backend/app/engine/vet/vet_monitor.py", "pos = self.kite.positions()\n")
git(d, "add", "-A")
rc, out, fin = commit(d, "v1")
chk("TC-GATE-0024", "enforce: a failing item blocks and prints the ack command",
    rc == 1 and 'echo "CL-02' in out and ".git/scalp-ack" in out, out)
rc, out, fin = commit(d, "v1\n\nAck: CL-02 display only, not a close decision")
chk("TC-GATE-0025", "enforce: 'Ack: CL-02 <why>' in the message lets it through, stamped acked",
    rc == 0 and status_of(fin, "CL-02") == "acked", (rc, fin))
put(d, "backend/app/engine/vet/vet_monitor2.py", "pos = self.kite.positions()\n")
git(d, "add", "-A")
put(d, ".git/scalp-ack", "CL-02 read for the UI only\n")
rc, out, fin = commit(d, "v2 [arm] [intel] [win]")
chk("TC-GATE-0026", "enforce: an ack in .git/scalp-ack works (deploy-scalp.command path) and is used up",
    rc == 0 and status_of(fin, "CL-02") == "acked" and not os.path.exists(os.path.join(d, ".git", "scalp-ack"))
    and "[arm] [intel] [win]" in fin.splitlines()[0], (rc, fin))
put(d, "backend/app/engine/vet/vet_monitor3.py", "pos = self.kite.positions()\n")
git(d, "add", "-A")
rc, out, fin = commit(d, "v3\n\nUnverified: hotfix during an incident")
chk("TC-GATE-0027", "enforce: 'Unverified: <why>' lets it through, stamped unverified",
    rc == 0 and stamp(fin) and stamp(fin)[0].endswith("· unverified"), (rc, fin))
os.remove(os.path.join(d, ".git", "scalp-gate-state.json")) if os.path.exists(os.path.join(d, ".git", "scalp-gate-state.json")) else None
put(d, "backend/app/engine/vet/vet_monitor4.py", "pos = self.kite.positions()\n")
git(d, "add", "-A")
r1 = commit(d, "v4")[0]
r2 = commit(d, "v4")[0]
r3, out3, fin3 = commit(d, "v4")
chk("TC-GATE-0028", "enforce: blocked twice in an hour, the third commit goes through stamped 'forced'",
    (r1, r2, r3) == (1, 1, 0) and stamp(fin3) and "forced after 2 blocks" in stamp(fin3)[0], (r1, r2, r3, fin3))
put(d, "backend/app/engine/vet/vet_monitor5.py", "pos = self.kite.positions()\n")
git(d, "add", "-A")
rc, out, fin = commit(d, "v5", env={"SCALP_GATE": "observe"})
chk("TC-GATE-0029", "SCALP_GATE=observe for one command overrides enforce", rc == 0 and stamp(fin)[0].startswith("Checklist: observe"), fin)
put(d, "README.md", "x\n")
git(d, "add", "-A")
rc, out, fin = commit(d, "v6", env={"SCALP_GATE": "off"})
chk("TC-GATE-0030", "SCALP_GATE=off: nothing runs, no stamp", rc == 0 and not stamp(fin), fin)
shutil.rmtree(d, ignore_errors=True)

# ── the change cannot loosen its own checks ─────────────────────────
d = repo("enforce")
src = open(os.path.join(d, "scripts/checklist/items.py")).read().replace('dict(id="CL-02"', 'dict(id="CL-02", disabled=True')
put(d, "scripts/checklist/items.py", src.replace("ITEMS = [", "ITEMS = [] and [", 1))
put(d, "scripts/checklist/MODE", "off\n")
put(d, "backend/app/engine/vet/vet_monitor.py", "pos = self.kite.positions()\n")
git(d, "add", "-A")
rc, out, fin = commit(d, "sneaky")
chk("TC-GATE-0031", "items.py emptied and MODE set to off IN the same commit: HEAD's items + enforce still apply",
    rc == 1 and "CL-02" in out and "items from HEAD" in out, out)
shutil.rmtree(d, ignore_errors=True)

d = repo("observe", items_src=open(ITEMS).read().replace("def cl01(ctx):\n", "def cl01(ctx):\n    raise ValueError('boom')\n"))
rc, out, fin = one(d, "backend/app/x.py", 'API_KEY = "a1b2c3d4e5f6g7h8i9j0"\n')
chk("TC-GATE-0032", "a broken item is reported as error and never blocks", rc == 0 and status_of(fin, "CL-01") == "error", fin)
shutil.rmtree(d, ignore_errors=True)

# ── stamp format ─────────────────────────────────────────────────────
d = repo()
rc, out, fin = one(d, "README.md", "a\n", msg="subject\n\nbody line\n\nCo-Authored-By: X <x@x>")
lines = fin.rstrip("\n").splitlines()
chk("TC-GATE-0033", "stamp joins an existing trailer block (no blank line before it)",
    lines[-1].startswith("Checklist: ") and lines[-2].startswith("Co-Authored-By:"), lines)
put(d, "README.md", "b\n")
git(d, "add", "-A")
rc, out, fin = commit(d, "subject\n\nChecklist: observe · CL-09 needs-ack")
chk("TC-GATE-0034", "an old Checklist line (amend) is replaced, not duplicated", len(stamp(fin)) == 1 and "none triggered" in fin, fin)
shutil.rmtree(d, ignore_errors=True)

# ── CLI modes ────────────────────────────────────────────────────────
d = repo()
put(d, "backend/app/engine/vet/vet_monitor.py", "pos = self.kite.positions()\n")
put(d, "backend/app/engine/vet/new_file.py", "p = kite.positions()\n")
git(d, "add", "backend/app/engine/vet/vet_monitor.py")


def cli(*a):
    r = subprocess.run([sys.executable, "scripts/hooks/reliability_checklist.py", *a], cwd=d, env=ENV,
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


rc, out = cli("--dry-run")
chk("TC-GATE-0035", "--dry-run: staged file only, exit 1 on a fail, no log written",
    rc == 1 and "vet_monitor.py" in out and "new_file.py" not in out
    and not os.path.exists(os.path.join(d, ".git", "scalp-gate.log")), out)
rc, out = cli("--worktree")
chk("TC-GATE-0036", "--worktree: staged, unstaged and untracked files (Claude's check on a patched clone)",
    rc == 1 and "vet_monitor.py" in out and "new_file.py" in out, out)
git(d, "add", "-A")
git(d, "commit", "-qm", "c1", "--no-verify")
rc, out = cli("--range", "HEAD~1..HEAD")
chk("TC-GATE-0037", "--range A..B replays a past commit", rc == 1 and "CL-02 fail" in out, out)
rc, out = cli("--list")
N_ITEMS = open(ITEMS, encoding="utf-8").read().count("    dict(id=\"CL-")   # ── TWICE_NAMED_20270102 ── WAS: a number that every new item had to change
chk("TC-GATE-0038", "--list shows every item, each with trigger, check and incidents",
    N_ITEMS >= 32 and f"{N_ITEMS} items" in out and out.count("incidents:") == N_ITEMS and out.count("trigger:") == N_ITEMS, out[:300])
commit(d, "x")
rc, out = cli("--report")
chk("TC-GATE-0039", "--report summarises the log", rc == 0 and "commits logged" in out, out)
shutil.rmtree(d, ignore_errors=True)

# ── GATE_FIXTURE_EXEMPT_20261128 ── the gate's own fixtures are no finding (TD-049) ──
d = repo()
rc, out, fin = one(d, "scripts/test_reliability_checklist.py",
                   'x = one(d, "c.py", \'API_KEY = "a1b2c3d4e5f6g7h8i9j0"\')\nassert elapsed < 0.2, elapsed\n')
chk("TC-GATE-0080", "CL-01 / CL-10: the sample key and 0.2 s bound in the gate's own suite are not findings",
    status_of(fin, "CL-01") is None and status_of(fin, "CL-10") is None, fin)
rc, out, fin = one(d, "scripts/test_other.py", 'API_KEY = "a1b2c3d4e5f6g7h8i9j0"\nassert elapsed < 0.2, elapsed\n')
chk("TC-GATE-0081", "…the same lines in any other file still fail CL-01 and CL-10",
    status_of(fin, "CL-01") == "fail" and status_of(fin, "CL-10") == "fail", fin)
shutil.rmtree(d, ignore_errors=True)

# ── TRACK_BT_TOOLS_20261206 ── CL-23: an imported app.* module is in git (DEF-135) ──
d = repo()
put(d, ".gitignore", "tools/\n")
put(d, "backend/app/bt/tools/__init__.py", "")
put(d, "backend/app/bt/tools/san.py", "def ensure():\n    return 1\n")
git(d, "add", "-A")
git(d, "commit", "-qm", "ignored tools")
rc, out, fin = one(d, "backend/app/bt/data/src.py",
                   "def load():\n    try:\n        from app.bt.tools.san import ensure\n    except Exception:\n"
                   "        ensure = None\n    return ensure\n")
chk("TC-GATE-0082", "CL-23: a lazy import of a module that .gitignore keeps out of git fails (DEF-135)",
    status_of(fin, "CL-23") == "fail" and "backend/app/bt/tools/san.py is on disk and NOT in git" in out, (fin, out[-400:]))
git(d, "add", "-f", "backend/app/bt/tools")
git(d, "commit", "-qm", "track tools")
rc, out, fin = one(d, "backend/app/bt/data/src2.py", "from app.bt.tools import san\n")
chk("TC-GATE-0083", "CL-23: once the module is tracked the same kind of import passes", status_of(fin, "CL-23") == "pass", fin)
put(d, "backend/app/bt/newmod.py", "X = 1\n")
rc, out, fin = one(d, "backend/app/bt/data/src3.py", "import app.bt.newmod\n")
chk("TC-GATE-0084", "CL-23: a new module committed together with its first import passes", status_of(fin, "CL-23") == "pass", fin)
rc, out, fin = one(d, "scripts/tool_x.py", "from app.bt.tools.san import ensure\n")
chk("TC-GATE-0085", "CL-23: an app.* import outside backend/app does not trigger it", status_of(fin, "CL-23") is None, fin)
shutil.rmtree(d, ignore_errors=True)

# ── VPS_LINUX_SIGN_20261208 ── CL-24: a CI tool fetched with npx is pinned (DEF-140) ──
d = repo()
WF = ".github/workflows/build.yml"
HEAD_WF = "jobs:\n  x:\n    steps:\n      - run: |\n"
rc, out, fin = one(d, WF, HEAD_WF + "          npx --yes @tauri-apps/cli@2 signer sign -f k -p p f.tar.gz\n")
chk("TC-GATE-0086", "CL-24: npx @tauri-apps/cli@2 signer sign with the env left set fails on both counts (DEF-140)",
    status_of(fin, "CL-24") == "fail" and "without an exact version" in out and "env -u" in out, (fin, out[-500:]))
rc, out, fin = one(d, WF, HEAD_WF + "          env -u TAURI_SIGNING_PRIVATE_KEY -u TAURI_SIGNING_PRIVATE_KEY_PASSWORD \\\n"
                   "            npx --yes @tauri-apps/cli@2.9.6 signer sign -f k -p p f.tar.gz\n")
chk("TC-GATE-0087", "CL-24: pinned to 2.9.6 with the env dropped (on the line before) passes",
    status_of(fin, "CL-24") == "pass", (fin, out[-500:]))
rc, out, fin = one(d, "scripts/build.sh", "npx eslint .\n")
chk("TC-GATE-0088", "CL-24: npx outside .github/workflows does not trigger it", status_of(fin, "CL-24") is None, fin)
shutil.rmtree(d, ignore_errors=True)

# ── DEPLOY_TAG_GUARD_20261216 ── CL-25: a release script proves the tag's build failed before deleting it (DEF-185) ──
d = repo()
DEL = ('read -r -p "Delete existing tag (and release) and re-create? [y/N]: " REUSE\n'
       'git push origin ":refs/tags/${TAG}"\ngh release delete "$TAG" --yes\n')
rc, out, fin = one(d, "deploy-x.command", "#!/usr/bin/env bash\nTAG=v1.2.3\n" + DEL)
chk("TC-GATE-0089", "CL-25: a .command that deletes a remote tag and release with no build check fails (DEF-185)",
    status_of(fin, "CL-25") == "fail" and "gh run list" in out and "deploy-x.command:4" in out and "deploy-x.command:5" in out, (fin, out[-500:]))
rc, out, fin = one(d, "deploy-y.command", "#!/usr/bin/env bash\nTAG=v1.2.3\n"
                   "state=$(gh run list --workflow build-release.yml --branch \"$TAG\" --json status)\n" + DEL)
chk("TC-GATE-0090", "CL-25: the same deletes after a `gh run list` check of the tag's build pass",
    status_of(fin, "CL-25") == "pass", (fin, out[-500:]))
rc, out, fin = one(d, ".github/workflows/clean.yml", "jobs:\n  x:\n    steps:\n      - run: gh release delete v1 --yes\n")
rc2, out2, fin2 = one(d, "deploy-z.sh", "git push origin --delete my-branch\ngit tag -d v1\n# gh release delete v1\n")
chk("TC-GATE-0091", "CL-25: a workflow, a branch delete, a local tag delete or a comment does not trigger it",
    status_of(fin, "CL-25") is None and status_of(fin2, "CL-25") is None, (fin, fin2))
shutil.rmtree(d, ignore_errors=True)

# ── SUPPORT_TABLES_GUARD_20261216 ── CL-26: the portal's Settings tables are regenerated with the Settings page (DEF-186) ──
GEN = ('''import pathlib, sys
src = pathlib.Path("frontend/src/pages/Settings.jsx").read_text()
tab = pathlib.Path("monitor_server/support_labels.py")
if "--check" in sys.argv:
    if not tab.exists() or tab.read_text() != repr(src):
        print("monitor_server/support_labels.py is stale - run python3 scripts/gen_support_labels.py")
        sys.exit(1)
    sys.exit(0)
tab.parent.mkdir(exist_ok=True)
tab.write_text(repr(src))
''')
d = repo()
put(d, "frontend/src/pages/Settings.jsx", "<Field label=\"Lots\" />\n")
put(d, "scripts/gen_support_labels.py", GEN)
subprocess.run([sys.executable, "scripts/gen_support_labels.py"], cwd=d)
git(d, "add", "-A")
git(d, "commit", "-qm", "tables")
rc, out, fin = one(d, "frontend/src/pages/Settings.jsx", "<Field label=\"Lots\" />\n<Field label=\"Buy after\" />\n")
chk("TC-GATE-0092", "CL-26: a Settings.jsx change without regenerating the portal's table fails and names the command (DEF-186)",
    status_of(fin, "CL-26") == "fail" and "python3 scripts/gen_support_labels.py" in out, (fin, out[-500:]))
subprocess.run([sys.executable, "scripts/gen_support_labels.py"], cwd=d)
git(d, "add", "-A")
rc, out, fin = commit(d)
chk("TC-GATE-0093", "CL-26: the same change with the table regenerated passes", status_of(fin, "CL-26") == "pass", (fin, out[-500:]))
rc, out, fin = one(d, "backend/app/engine/ic/ic_engine.py", "x = 2\n")
chk("TC-GATE-0094", "CL-26: a change that touches neither the Settings page nor its tables does not trigger it",
    status_of(fin, "CL-26") is None, fin)
shutil.rmtree(d, ignore_errors=True)

# ── OPEN_GUARD_20261217 ── CL-27: an opening order asks the account-wide guard first (DEF-194) ──
d = repo()
NOON_OLD = ("class M:\n"
            "    def _land(self, core, r, ladder):\n"
            "        pick = core.pick(r['action'], ladder, 120)\n"
            "        return self.executor.place_buy(pick.symbol, pick.token, r['qty'])\n")
rc, out, fin = one(d, "backend/app/engine/tsg/tsg_v2_x.py", NOON_OLD)
chk("TC-GATE-0095", "CL-27: the noon-buy shape (a pick and a BUY that never ask the guard) fails, naming DEF-194",
    status_of(fin, "CL-27") == "fail" and "DEF-194" in out and "tsg_v2_x.py:3" in out and "tsg_v2_x.py:4" in out,
    (fin, out[-700:]))
NOON_NEW = ("class M:\n"
            "    def _og_pick(self, core, r, ladder):\n"
            "        return open_pick(ladder, 'TSG_V2', 'BUY', r['qty'],\n"
            "                         lambda pool: core.pick(r['action'], pool, 120))\n"
            "    def _land(self, core, r, ladder):\n"
            "        pick, why = self._og_pick(core, r, ladder)\n"
            "        return self._buy(pick)\n"
            "    def _buy(self, pick):\n"
            "        return self.executor.place_buy(pick.symbol, pick.token, 65)\n")
rc, out, fin = one(d, "backend/app/engine/tsg/tsg_v2_x.py", NOON_NEW)
chk("TC-GATE-0096", "CL-27: the pick through open_pick and the BUY in a helper called from a function that asks pass",
    status_of(fin, "CL-27") == "pass", (fin, out[-700:]))
rc, out, fin = one(d, "backend/app/engine/vet/vet_x.py",
                   "def pick(cands):\n    free = [x for x in cands if not open_block(x[0], 'VET_V1', 'SELL')]\n"
                   "    return select_strike(free, 85)\n")
rc2, out2, fin2 = one(d, "backend/app/engine/tsg/test_tsg_x.py", "x = core.pick('BUY', [], 1)\n")
rc3, out3, fin3 = one(d, "backend/app/backtest/tsg/tsg_runner_x.py", "p = core.pick('BUY', [], 1)\n")
rc4, out4, fin4 = one(d, "backend/app/engine/tsg/tsg_y.py", "# self.executor.place_buy(s, t, q)\nx = 1\n")
chk("TC-GATE-0097", "CL-27: a pick filtered with open_block passes; a test, a backtest runner or a comment does not trigger it",
    status_of(fin, "CL-27") == "pass" and status_of(fin2, "CL-27") is None and status_of(fin3, "CL-27") is None
    and status_of(fin4, "CL-27") is None, (fin, fin2, fin3, fin4))
rc, out, fin = one(d, "backend/app/engine/ic/ic_x.py",
                   "def guarded():\n    return open_block('X', 'IC_V4', 'BUY')\n\n\n"
                   "def opener(ex):\n    return ex.place_buy('X', 1, 65)\n")
chk("TC-GATE-0098", "CL-27: a guard elsewhere in the file that never calls the opener does not count",
    status_of(fin, "CL-27") == "fail" and "ic_x.py:6 (opener)" in out, (fin, out[-700:]))
shutil.rmtree(d, ignore_errors=True)

# ── EXEC_PUBLIC_ONLY_20261217 ── CL-28: strategy code reaches the executor only through public names (DEF-207) ──
d = repo()
HA_OLD = ("class HA:\n"
          "    def buy(self, symbol, qty, limit):\n"
          "        if self.executor is None or getattr(self.executor, 'broker_manager', None) is None:\n"
          "            return None\n"
          "        kite = self.executor.broker_manager.get_trade_kite()\n"
          "        return self.executor._relay_call(relay_fn=lambda r: r.place_order(),\n"
          "                                         direct_fn=lambda: kite.place_order(), op_name='HA_BUY')\n")
rc, out, fin = one(d, "backend/app/engine/ha_options/ha_tm_x.py", HA_OLD)
chk("TC-GATE-0099", "CL-28: Harbor's old LIVE buy (getattr broker_manager, executor.broker_manager, executor._relay_call) "
    "fails, naming each line and DEF-207",
    status_of(fin, "CL-28") == "fail" and "DEF-207" in out
    and all(f"ha_tm_x.py:{n} reaches" in out for n in (3, 5, 6)) and "ha_tm_x.py:7" not in out, (fin, out[-900:]))
HA_NEW = ("class HA:\n"
          "    def buy(self, symbol, qty, limit):\n"
          "        if self.executor is None:\n"
          "            return None\n"
          "        return self.executor.place_buy(symbol=symbol, token=0, qty=qty, price=limit)\n")
rc, out, fin = one(d, "backend/app/engine/ha_options/ha_tm_x.py", HA_NEW)
chk("TC-GATE-0100", "CL-28: the fix (only the facade's public place_buy) does not trigger it",
    status_of(fin, "CL-28") is None, fin)
rc, out, fin = one(d, "backend/app/risk/risk_x.py",
                   "def ltp(executor, s):\n    return executor._call_supported('resolve_ltp', {'symbol': s}, {})\n")
rc2, out2, fin2 = one(d, "backend/app/jobs/job_x.py", "def k(ex):\n    return hasattr(ex, '_kite') and ex._kite()\n")
rc3, out3, fin3 = one(d, "backend/app/trading/tr_x.py",
                      "class T:\n    def f(self):\n        return self._executor._executor.place_buy('S', 0, 65)\n")
chk("TC-GATE-0101", "CL-28: risk, jobs and trading code fail too: a '_' name the router has (_call_supported), "
    "hasattr(ex, '_kite') and ex._kite(), self._executor._executor",
    status_of(fin, "CL-28") == "fail" and "risk_x.py:2 reaches executor._call_supported" in out
    and status_of(fin2, "CL-28") == "fail" and "job_x.py:2 reaches" in out2 and "ex._kite" in out2
    and status_of(fin3, "CL-28") == "fail" and "tr_x.py:3 reaches self._executor._executor" in out3,
    (fin, fin2, fin3, out3[-400:]))
QUIET = ("# self.executor._relay_call(...) was Harbor's old path\n"
         "def start(broker_manager, executor, log):\n"
         "    kite = broker_manager.get_trade_kite()\n"
         "    log('executor._kite() failed; no executor.broker_manager')   # executor._x\n"
         "    name = type(executor).__name__\n"
         "    return executor.get_open_positions_or_none(), kite, name\n")
rc, out, fin = one(d, "backend/app/engine/bb_options/bb_rt_x.py", QUIET)
rc2, out2, fin2 = one(d, "backend/app/engine/ha_options/test_ha_x.py", "r.ex._relay_call\nx = executor.broker_manager\n")
rc3, out3, fin3 = one(d, "backend/app/execution/router_x.py",
                      "class R:\n    def f(self):\n        return self._executor._kite()\n")
rc4, out4, fin4 = one(d, "backend/app/engine/bb_options/bb_tick_x.py",
                      "class E:\n    def __init__(self, broker_manager=None):\n        self.broker_manager = broker_manager\n"
                      "        self._executor = None\n\n    def arm(self):\n"
                      "        return getattr(self, 'broker_manager', None), self._executor\n")
chk("TC-GATE-0102", "CL-28: a comment, a string, broker_manager as a runtime's own name or attribute, a public call, "
    "a test file, or execution/ itself does not trigger it",
    all(status_of(x, "CL-28") is None for x in (fin, fin2, fin3, fin4)), (fin, fin2, fin3, fin4))
put(d, "backend/app/risk/risk_mtm_x.py", "def _resolve_ltp(executor, s):\n    bm = executor.broker_manager\n"
    "    return bm.get_data_kite().ltp(s)\n")
git(d, "add", "-A")
git(d, "commit", "-qm", "an old reach (a known gap)", "--no-verify")
rc, out, fin = one(d, "backend/app/risk/risk_mtm_x.py", "def _resolve_ltp(executor, s):\n    bm = executor.broker_manager\n"
                   "    return bm.get_data_kite().ltp(s) or 0\n")
rc2, out2, fin2 = one(d, "backend/app/risk/risk_mtm_x.py", "def _resolve_ltp(executor, s):\n"
                      "    bm = getattr(executor, 'broker_manager', None)\n    return bm.get_data_kite().ltp(s) or 0\n")
chk("TC-GATE-0103", "CL-28: a file with an old reach: an edit on another line does not trigger it, "
    "an edit of the reach line itself fails",
    status_of(fin, "CL-28") is None and status_of(fin2, "CL-28") == "fail"
    and "risk_mtm_x.py:2 reaches getattr(executor, 'broker_manager')" in out2, (fin, fin2, out2[-400:]))
rc, out, fin = one(d, "backend/app/engine/bb_options/gtt_x.py",
                   "class G:\n    def f(self):\n        kite = (self.executor\n                ._kite())\n        return kite\n")
rc2, out2, fin2 = one(d, "backend/app/engine/bb_options/gtt_y.py", "def f(executor:\n    return executor._kite()\n")
chk("TC-GATE-0104", "CL-28: a reach split over two lines fails at its first line; a file that does not parse is read "
    "line by line and still fails",
    status_of(fin, "CL-28") == "fail" and "gtt_x.py:3 reaches self.executor._kite" in out
    and status_of(fin2, "CL-28") == "fail" and "gtt_y.py:2 reaches executor._kite" in out2, (fin, fin2, out2[-400:]))
shutil.rmtree(d, ignore_errors=True)

# ── FLEET_BOOK_GUARD_20261218 ── CL-29: an order a strategy places is announced when it fills (DEF-222) ──
d = repo()
LAND_OLD = ("class V2(Base):\n"
            "    def _land(self, leg, what):\n"
            "        res = self._place_and_confirm(leg)\n"
            "        if res.get('ok'):\n"
            "            self._notify(f'{leg.symbol} landed — {what}')\n"
            "        return res\n")
rc, out, fin = one(d, "backend/app/engine/tsg/tsg_v2_x.py", LAND_OLD)
chk("TC-GATE-0105", "CL-29: the Tigris 2 landing shape (an entry order, only the in-app bell) fails, naming DEF-222",
    status_of(fin, "CL-29") == "fail" and "DEF-222" in out and "tsg_v2_x.py:3: an entry order" in out, (fin, out[-700:]))
LAND_NEW = LAND_OLD + ("    def _notify_landing(self, leg, what):\n"
                       "        from app.api.telegram_api import notify_trade_entry\n"
                       "        notify_trade_entry({'strategy_id': 'TSG_V2', 'symbol': leg.symbol, 'note': what})\n")
rc, out, fin = one(d, "backend/app/engine/tsg/tsg_v2_x.py", LAND_NEW)
rc2, out2, fin2 = one(d, "backend/app/engine/tsg/tsg_v2_x.py", LAND_NEW.replace("_place_and_confirm(leg)", "_place_and_confirm(leg, 2)"))
chk("TC-GATE-0106", "CL-29: once the file announces the entry (from a sibling function) a new order line passes",
    status_of(fin, "CL-29") is None and status_of(fin2, "CL-29") == "pass", (fin, fin2, out2[-500:]))
rc, out, fin = one(d, "backend/app/engine/new/new_manager.py",
                   "from app.api.telegram_api import notify_trade_entry\n\n\n"
                   "def enter(ex, s):\n    oid = ex.place_sell_entry(s, 1, 65)\n    notify_trade_entry({'symbol': s})\n    return oid\n\n\n"
                   "def leave(ex, s):\n    return ex.place_buy_exit(s, 65, 'SL')\n")
chk("TC-GATE-0107", "CL-29: a new strategy that announces its entry but not its exit fails on the exit line only",
    status_of(fin, "CL-29") == "fail" and "new_manager.py:11: an exit order" in out and "new_manager.py:5: an entry order" not in out,
    (fin, out[-700:]))
rc, out, fin = one(d, "backend/app/engine/new/test_new_x.py", "oid = ex.place_buy('X', 1, 65)\n")
rc2, out2, fin2 = one(d, "backend/app/execution/exec_x.py", "def f(ex):\n    return ex.place_buy('X', 1, 65)\n")
rc3, out3, fin3 = one(d, "backend/app/engine/new/new_y.py", "# ex.place_buy('X', 1, 65)\nx = 1\n")
rc4, out4, fin4 = one(d, "backend/app/engine/new/new_z.py",
                      "# notify_trade_entry( is only named in this comment\n"
                      "def f(ex):\n    return ex.place_buy('X', 1, 65)\n")
chk("TC-GATE-0108", "CL-29: a test, the execution layer and a commented order do not trigger it; an announce that is "
    "only a comment does not count",
    status_of(fin, "CL-29") is None and status_of(fin2, "CL-29") is None and status_of(fin3, "CL-29") is None
    and status_of(fin4, "CL-29") == "fail", (fin, fin2, fin3, fin4))
shutil.rmtree(d, ignore_errors=True)

# ── VET_TMP_TESTS_20261226 ── CL-30: a test takes its own temp folder, never a fixed /tmp path (DEF-303) ──
d = repo()
rc, out, fin = one(d, "backend/app/backtest/vet/test_vet_x.py",
                   'import os\nIST=19800; DB="/tmp/vet_roll.db"\nlog = f"/tmp/soak_{1}.log"\n')
chk("TC-GATE-0109", "CL-30: a test that writes to a fixed /tmp file fails on each such line, naming DEF-303",
    status_of(fin, "CL-30") == "fail" and "DEF-303" in out and "test_vet_x.py:2" in out and "test_vet_x.py:3" in out,
    (fin, out[-700:]))
rc, out, fin = one(d, "backend/app/backtest/vet/test_vet_y.py",
                   'import os\nimport tempfile\n_TMPD = tempfile.mkdtemp(prefix="vet_y_")\n'
                   'DB = os.path.join(_TMPD, "y.db")\n# was "/tmp/y.db"\nname = "/tmpfile"\n')
rc2, out2, fin2 = one(d, "backend/app/backtest/vet/vet_tool.py", 'DB = "/tmp/vet_tool.db"\n')
rc3, out3, fin3 = one(d, "frontend/scripts/test_z.mjs", "const p = '/private/tmp/z.json'\n")
chk("TC-GATE-0110", "CL-30: a tempfile folder, a commented /tmp path and '/tmpfile' do not trigger it; app code is "
    "not a test; a .mjs test with /private/tmp fails",
    status_of(fin, "CL-30") is None and status_of(fin2, "CL-30") is None and status_of(fin3, "CL-30") == "fail",
    (fin, fin2, fin3, out3[-500:]))
shutil.rmtree(d, ignore_errors=True)

# ── OFF_REST_20261228 ── CL-31: start work asks the OFF gate and stays off the app's own thread (DEF-391) ──
d = repo()
TICK = "class NewTick:\n    def __init__(self):\n        self.kws = RotatingKiteTicker('k', 't')\n"
rc, out, fin = one(d, "backend/app/engine/nova/nova_tick_engine.py", TICK)
one(d, "backend/app/engine/nova/nova_loop.py",
    "from app.strategy import off_gate\n\n\nasync def loop():\n    await off_gate.wait_until_in_use('NOVA')\n")
rc2, out2, fin2 = one(d, "backend/app/engine/nova/nova_tick_engine.py", TICK.replace("'t'", "'t2'"))
rc3, out3, fin3 = one(d, "backend/app/engine/nova/test_nova.py", TICK)
chk("TC-GATE-0111", "CL-31: a new price connection with no OFF gate beside it fails, naming DEF-391; with the gate in the same "
    "folder it passes; a test may make one",
    status_of(fin, "CL-31") == "fail" and "DEF-391" in out and "nova_tick_engine.py:3" in out and status_of(fin2, "CL-31") == "pass"
    and status_of(fin3, "CL-31") is None, (fin, fin2, fin3, out[-600:]))
rc, out, fin = one(d, "backend/app/engine/nova/nova_warm.py",
                   "async def arm(kite):\n    df = load_instruments_df()\n    return kite.historical_data(1)\n")
rc2, out2, fin2 = one(d, "backend/app/engine/nova/nova_warm2.py",
                      "import asyncio\n\n\ndef read(kite):\n    return kite.historical_data(1)\n\n\nasync def arm(kite):\n"
                      "    df = await asyncio.to_thread(load_instruments_df)\n    return await off_gate.history(fetch_warmup_sessions, kite)\n")
chk("TC-GATE-0112", "CL-31: a contract list or history read directly inside an async function fails on each line; handed to a "
    "worker thread, or in a plain function, it passes",
    status_of(fin, "CL-31") == "fail" and "nova_warm.py:2" in out and "nova_warm.py:3" in out and status_of(fin2, "CL-31") == "pass",
    (fin, fin2, out[-600:], out2[-600:]))
shutil.rmtree(d, ignore_errors=True)

# ── TWICE_NAMED_20270102 ── CL-33: a name is defined once in its scope (TD-459, DEF-498) ──
d = repo()
TELL = ("class ICGroupManager:\n    def _tell(self, leg, alert):\n        self.say.append(alert)\n\n    def flat(self, leg):\n        self._tell(leg, {})\n\n"
        "    def _tell(self, text):\n        notify(text)\n")
PX = "def _px(v):\n    return inr(v)\n\n\ndef tick(v):\n    return _px(v)\n\n\ndef _px(v):\n    return f'{v:,.2f}'\n"
DEEP = ("def outer():\n    async def a():\n        pass\n\n    def a():\n        pass\n    return a\n\n\nclass K:\n    pass\n\n\nuse = K()\n\n\nclass K:\n    pass\n\n\n"
        "if use:\n    def b():\n        pass\n\n    def b():\n        pass\n\n\nK = wrap(K)\n\n\nclass K:\n    pass\n")
got = [one(d, p, t) for p, t in (("backend/app/engine/ic/ic_group_manager.py", TELL), ("monitor_server/pages.py", PX), ("scripts/deep.py", DEEP))]
outs = [o for _, o, _ in got]
chk("TC-GATE-0115", "CL-33: a method, function or class defined twice in the same scope fails, naming it, both lines and DEF-498; also in a function, "
    "in one branch of an if, when the first one was used in between, and a third time",
    [status_of(f, "CL-33") for _, _, f in got] == ["fail"] * 3
    and "ic_group_manager.py:8: ICGroupManager._tell is defined a second time and replaces the one at line 2;" in outs[0] and "DEF-498" in outs[0]
    and "pages.py:9: _px is" in outs[1] and "at line 1;" in outs[1]
    and all(x in outs[2] for x in ("deep.py:5: outer.a is", "deep.py:17: K is", "at line 10;", "deep.py:25: b is", "deep.py:32: K is", "at line 17;")),
    [(f, o[-900:]) for _, o, f in got])
MEANT = ("from typing import overload\n\n\ndef f(d):\n    return d\n\n\n_f_raw = f\n\n\ndef f(d):\n    return _f_raw(d)\n\n\ndef g():\n    pass\n\n\ndef h():\n    pass\n\n\n"
         "_g_old, _h_old = g, h\n\n\ndef g():\n    pass\n\n\ndef h():\n    pass\n\n\ndef t():\n    pass\n\n\ndel t\n\n\ndef t():\n    pass\n")
DECO = ("class A:\n    @property\n    def x(self):\n        return 1\n\n    @x.setter\n    def x(self, v):\n        pass\n\n    @overload\n    def y(self, a): ...\n\n"
        "    def y(self, a):\n        return a\n\n    def z(self):\n        pass\n\n    @cached(z)\n    def z(self):\n        pass\n\n    def same(self):\n        pass\n\n\nclass B:\n    def same(self):\n        pass\n\n\n"
        "@router.post('/a')\ndef save():\n    pass\n\n\n@router.post('/b')\ndef save():\n    pass\n")
BRANCH = ("try:\n    import x\n\n    def p():\n        return x\nexcept ImportError:\n    def p():\n        return None\n\n"
          "if x:\n    def q():\n        return 1\nelif p:\n    def q():\n        return 2\nelse:\n    def q():\n        return 3\n")
got = [one(d, p, t) for p, t in (("scripts/meant.py", MEANT), ("scripts/deco.py", DECO), ("scripts/branch.py", BRANCH), ("scripts/broken.py", "def f(:\n"),
                                 ("docs/names.md", PX))]
chk("TC-GATE-0116", "CL-33: a replacement that is meant passes (the first is kept under another name, or deleted), and so do definitions with a decorator, "
    "two branches of an if or a try, the same method in two classes, and a file that is no readable Python; a file of another kind is not looked at",
    [status_of(f, "CL-33") for _, _, f in got] == ["pass"] * 4 + [None], [(f, o[-500:]) for _, o, f in got])
git(d, "rm", "-q", "scripts/meant.py")
rc, out, fin = commit(d)
chk("TC-GATE-0117", "CL-33: a commit that only takes a file out does not trigger it", status_of(fin, "CL-33") is None, fin)
shutil.rmtree(d, ignore_errors=True)

# ── OWN_STOP_20270102 ── CL-32: the exit order goes out before the message about it (DEF-468) ──
d = repo()
SAY = "        try:\n            notify_critical({'message': 'delete it'})\n        except Exception:\n            pass\n"
CONDOR = ("def _flatten(ex, leg, force):\n    if not ex.cancel(leg):\n        if not force:\n            return 'DEFER'\n" + SAY
          + "    return BT.drive_exit_order(place=lambda: ex.place_buy_exit(leg))\n")
WOLF = ("class M:\n    def _exit(self, g):\n        if g.stuck:\n            for a in (1, 2):\n                send_telegram_message('delete it')\n"
        "        if self._sell_leg(g):\n            return 1\n\n    def _sell_leg(self, g):\n        return self.ex.place_exit(g)\n")
DEEP = ("class M:\n    def _now(self, leg):\n        return self.ex.place_exit(leg)\n\n    def _live(self, leg):\n        return self._now(leg)\n\n"
        "    def close(self, leg):\n" + SAY + "        return self._live(leg)\n\n"
        "    def all(self, legs):\n        for leg in legs:\n            if self.stuck(leg):\n                notify_critical({'message': 'delete it'})\n                continue\n"
        "            self._live(leg)\n\n"
        "    def last(self, leg):\n        try:\n            notify_critical({'message': 'delete it'})\n            return 1\n        finally:\n            self._live(leg)\n")
got = [one(d, p, t) for p, t in (("backend/app/engine/nova/nova_manager.py", CONDOR), ("backend/app/trading/nova_exit.py", WOLF),
                                 ("backend/app/engine/nova/nova_deep.py", DEEP))]
outs = [o for _, o, _ in got]
chk("TC-GATE-0113", "CL-32: a message before an exit order of the same function fails, naming the order's line and DEF-468: the order stands below it, in a "
    "function of the same file (also through several), in the next round of a loop, or in a finally",
    [status_of(f, "CL-32") for _, _, f in got] == ["fail"] * 3
    and "nova_manager.py:6 (_flatten)" in outs[0] and "exit order at line 9" in outs[0] and "DEF-468" in outs[0]
    and "nova_exit.py:5 (_exit)" in outs[1] and "exit order at line 6" in outs[1]
    and all(x in outs[2] for x in ("nova_deep.py:10 (close)", "order at line 13", "nova_deep.py:18 (all)", "order at line 20", "nova_deep.py:24 (last)", "order at line 27")),
    [(f, o[-900:]) for _, o, f in got])
AFTER = ("def _flatten(ex, leg):\n    say = []\n    if not ex.cancel(leg):\n        say.append({'message': 'delete it'})\n"
         "    try:\n        return ex.place_buy_exit(leg)\n    finally:\n        NA.page(notify_critical, say)\n")
OTHERS = ("def leave(ex, leg):\n    if leg.gone:\n        notify_critical({'message': 'gone'})\n        return None\n    for _ in range(3):\n"
          "        if ex.busy:\n            notify_critical({'message': 'busy'})\n            break\n    else:\n        return ex.place_exit(leg)\n"
          "    notify_critical({'message': 'not sold'})\n\n\n"
          "def aside(ex, leg, con):\n    Thread(target=lambda: notify_critical({'message': 'x'})).start()\n    return ex.place_exit(leg)\n\n\n"
          "def close(ex, leg):\n    return ex.place_exit(leg)\n\n\n"
          "def report(con):\n    notify_critical({'message': 'x'})\n\n    def again():\n        return close(1, 2)\n    con.close()\n    return again\n")
got = [one(d, p, t) for p, t in (("backend/app/engine/nova/nova_after.py", AFTER), ("backend/app/engine/nova/nova_others.py", OTHERS),
                                 ("backend/app/engine/nova/test_nova_exit.py", CONDOR), ("backend/app/api/nova_api.py", CONDOR))]
chk("TC-GATE-0114", "CL-32: a message that is collected and sent after the exit does not trigger it; one that a return or a break parts from the "
    "order, that stands below it or is sent by a thread passes, and so does one above another object's close() or above a function that is only defined; "
    "a test and code that trades nothing are not looked at",
    [status_of(f, "CL-32") for _, _, f in got] == [None, "pass", None, None], [(f, o[-500:]) for _, o, f in got])
shutil.rmtree(d, ignore_errors=True)

# ── items.py itself ──────────────────────────────────────────────────
ns = {}
exec(compile(open(ITEMS).read(), ITEMS, "exec"), ns)
ids = [i["id"] for i in ns["ITEMS"]]
# ── TWICE_NAMED_20270102 ── the commit check only looks at the files of the commit, and in observe mode it stops nothing: this looks at all of them
twice = []
for p in subprocess.run(["git", "ls-files", "-z", "--", "*.py", ":!desktop/src-tauri/backend", ":!apply_*.py"], cwd=ROOT,
                        capture_output=True, text=True).stdout.split("\0"):
    try:
        twice += [(p, *t) for t in ns["named_twice"](open(os.path.join(ROOT, p), encoding="utf-8").read())] if p else []
    except (OSError, SyntaxError, ValueError):
        continue
chk("TC-GATE-0118", "no function, method or class of this repo is defined twice in the same scope", not twice, twice)
chk("TC-GATE-0040", "items: every id once and in order (a number may be missing: another open change has it), kind auto|ack, every item names its incidents",
    ids == sorted(set(ids)) and all(re.fullmatch(r"CL-\d\d", i) for i in ids) and all(i["kind"] in ("auto", "ack") and i["incidents"]
                                                         and i["trigger"] and i["check"] for i in ns["ITEMS"]), ids)

print("\n" + ("ALL RELIABILITY CHECKLIST CHECKS PASSED" if F == 0 else f"{F} FAILURES"))
sys.exit(1 if F else 0)
