#!/usr/bin/env python3
# scripts/mutation/mutmut_run.py — ── MUTMUT_20261117 ── (TD-043) · MUT_SKIP_LOGS_20261122 (DEF-083)
#   · MUT_TMP_SWEEP_20261122 (DEF-085) · MUT_TMP_EXITS_20261228 (DEF-380)
#
# Weekend mutation testing (mutmut 3) of the safety-critical backend modules.
# Offline, resumable, and it never touches the live app: every module runs in
# its own copy under --work (default ~/scalp-mutation), with HOME pointed at
# an empty folder there, SCALP_TEST_MODE=1, broker/Telegram secrets stripped
# from the environment and every non-loopback socket blocked.
#
#   python3 scripts/mutation/mutmut_run.py --setup        once, online: venv + mutmut (from the
#                                                         backend venv's Python; --python PATH)
#   python3 scripts/mutation/mutmut_run.py                all modules (resumes)
#   python3 scripts/mutation/mutmut_run.py broker_truth kill_switch
#   python3 scripts/mutation/mutmut_run.py --summary      table only, runs nothing
#   python3 scripts/mutation/mutmut_run.py --fresh exit_order_driver   drop results first
#   options: --work DIR  -j N (parallel mutants, default CPUs-1)
#            --budget-min M (stop a module after M minutes; the next run resumes)
#            --list (modules, files, suites)
#
# Ctrl-C, a sleep or a crash loses at most the mutants in flight: mutmut keeps
# every result in <work>/<module>/mutants/**.meta and a rerun skips them. A
# module whose source or suites changed since its results were taken
# starts again by itself. Console output is the summary table; mutmut's own
# output goes to <work>/<module>/mutmut.log, survivors (file:line + diff) to
# <work>/<module>/survivors.txt, and the table to <work>/SUMMARY.md.
# Stdlib only (runs on the system python3; mutmut lives in <work>/.venv).
import argparse
import ast
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BACKEND = os.path.join(ROOT, "backend")
HERE = os.path.dirname(os.path.abspath(__file__))
FENCE = "MUTMUT_20261117"
MUTMUT_PIN = "mutmut==3.8.1"
PYTEST_PIN = "pytest==8.3.4"

E, N = "app/execution/", "app/engine/"
MODULES = {
    # broker truth / strict reads + shared-contract LEDGER + exit-once + blind-stop + kill list
    "broker_truth": {
        "file": E + "broker_truth.py",
        "reach": r"broker_truth|_manager\b|_live_core|test_fleet_live|kill_switch",
        "suites": [E + "test_broker_truth.py", E + "test_strict_reads_all.py", E + "test_blind_stop.py",
                   E + "test_instance_guard.py", E + "test_mutmut_safety.py",
                   N + "test_exit_once_restart.py", N + "test_entry_reservation.py",
                   N + "test_tigris_exit_restart.py", N + "tma/test_tma_exit_paths.py",
                   N + "test_safety_layers.py", N + "test_fleet_live.py", N + "test_fleet_adversarial.py"],
    },
    # the order executor (Kite orders, GTTs, re-peg, wing fill)
    "zerodha_executor": {
        "file": E + "zerodha_executor.py",
        "reach": r"zerodha_executor|ZerodhaExecutor|testkit_fake_kite|test_fleet_live",
        "suites": [E + "test_order_once.py", E + "test_executor_pricing.py", E + "test_gtt_verify_strict.py",
                   E + "test_oco_stop_buffer.py", E + "test_wing_fast_fill.py", E + "test_exit_latency.py",
                   E + "test_order_latency.py", E + "test_exit_repeg_fast.py", E + "test_instance_guard.py",
                   "app/slippage/test_slip.py", E + "test_zerodha_relay_contract.py",   # ZERODHA_RELAY_CONTRACT_20261126 (TD-075)
                   N + "test_fleet_live.py"],
    },
    # what strategies call instead of the executor
    "execution_router": {
        "file": E + "execution_router.py",
        "reach": r"execution_router|ExecutionRouter|test_fleet_live",
        "suites": [E + "test_execution_router_contract.py", E + "test_execution_router_forwarding.py",   # ROUTER_FORWARDING_20261128 (TD-076)
                   E + "test_strict_reads_all.py",
                   E + "test_gtt_verify_strict.py", E + "test_oco_stop_buffer.py", E + "test_exit_latency.py",
                   E + "test_exit_repeg_fast.py", E + "test_wing_fast_fill.py", N + "test_fleet_live.py"],
    },
    # exit drivers
    "exit_order_driver": {
        "file": E + "exit_order_driver.py",
        "reach": r"exit_order_driver|drive_exit_order|_trade_manager|_group_manager|vet_manager|tsg_manager|"
                 r"wing_entry|test_fleet_live",
        "suites": [E + "test_exit_repeg_fast.py", E + "test_mutmut_safety.py"],
    },
    "kill_switch": {
        "file": E + "kill_switch.py",
        "reach": r"kill_switch",
        "suites": [E + "test_kill_switch.py", E + "test_kill_switch_adapters.py",   # KILL_ADAPTER_TESTS_20261126 (TD-074)
                   "app/trading/test_fleet_modes.py", E + "test_mutmut_safety.py"],
    },
}
ORDER = list(MODULES)
# Besides the suites named above, any backend suite that mentions a module's
# "reach" words (the module, its callers, the fleet harness) is offered to
# mutmut, which then keeps per function only the suites that really reach it.
REACH_SKIP = ("app/backtest/", "app/api/", "app/tests/", "app/dev/", "app/tools/")


# Never offered, whatever else says: live probes and real credentials (DEF-047), the Mac's own data.
NEVER = {
    "app/tools/test_zerodha_executor.py": "builds a real Kite executor from hard-coded credentials (DEF-047)",
    "app/tests/test_historical_candles.py": "calls the Kite historical API (live probe)",
    "app/tests/test_zerodha_historical.py": "calls Kite (live probe)",
    "app/tests/test_strategy_entry.py": "needs the Mac's recorded candles",
    "app/dev/test_paper_eod.py": "runs against the Mac's app.db",
    # ── MUT_ALERT_WORDS_20261227 ── (DEF-326) it failed before the first mutant: two modules went unscored
    "app/event_bus/test_alert_words.py": "reads the alert texts in the source; mutmut's copy of a module holds "
                                         "every mutant at once, so it finds made-up ones",
}


def ci_lists():
    """NEVER + CI's SKIP / KNOWN_FAIL (scripts/ci/run_ci_suites.py, if the repo has it), as
    backend-relative paths -> reason. Never offered to mutmut: live probes, credentials, failing on main."""
    out = dict(NEVER)
    try:
        with open(os.path.join(ROOT, "scripts", "ci", "run_ci_suites.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError):
        return out
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(getattr(t, "id", "") in ("SKIP", "KNOWN_FAIL") for t in n.targets):
            try:
                for k, v in ast.literal_eval(n.value).items():
                    if k.startswith("backend/"):
                        out[k[len("backend/"):]] = str(v)
            except ValueError:
                pass
    return out

# broker_truth holds five safety areas; the table splits it by function name.
AREAS = [
    ("kill list", r"GttKillList|_kill_dir|fired_gtt_orders"),
    ("blind stop", r"blind_stop_orders|foreign_exit_fill"),
    ("exit once", r"exit_intent|_intent_|send_exit_once|find_tagged|ExitCheckPending|_app_orders|"
                  r"note_app_order|claim_orders|reset_app_orders|app_order_ids"),
    ("ledger", r"LiveLedger|_db_holders|_same_account|own_net_qty|_exit_order_seen|flat_proven|expected_net"),
    ("strict reads", r"read_positions|read_gtts|_strict_capable|infer_allowed|positions_strict|gtts_strict|"
                     r"session_open|BrokerUnreadable"),
]
STATUS = {1: "killed", 3: "killed", 0: "survived", 5: "no tests", 33: "no tests", 34: "skipped",
          36: "timeout", -24: "timeout", 24: "timeout", 152: "timeout", 255: "timeout", 37: "type check"}
SECRET_ENV = re.compile(r"KITE|ZERODHA|DHAN|ANGEL|TELEGRAM|TOKEN|SECRET|PASSWORD|API_KEY|TOTP|LICEN[CS]E",
                        re.I)
COPY_SKIP = {"__pycache__", "venv", ".venv", "build", "dist", "node_modules", ".pytest_cache", "mutants"}
# MUT_SKIP_LOGS_20261122 (DEF-083): the app's own run-time logs (backend/app/state/logs, 100+ MB)
# are no source and no test reads them; copied per module (and again into mutants/) they filled the disk.
SKIP_REL = (os.path.join("app", "state", "logs"),)


# ── helpers (tested by test_mutmut_run.py) ────────────────────────────────────
def area_of(mutant_name):
    for name, rx in AREAS:
        if re.search(rx, mutant_name):
            return name
    return "other"


def status_of(code):
    if code is None:
        return "not checked"
    return STATUS.get(code, "suspicious")


def suite_kind(path):
    """pytest or script, by CI's rule (scripts/ci/run_ci_suites.py): a file that imports pytest,
    or defines test_ functions with no runner of its own (or a pytest one), runs under pytest."""
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, ValueError):
        return None
    has_main = has_tests = imports_pytest = main_pytest = False
    for n in tree.body:
        mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
            [n.module] if isinstance(n, ast.ImportFrom) and n.module else []
        imports_pytest |= any(x.split(".")[0] == "pytest" for x in mods)
        has_tests |= isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
        if isinstance(n, ast.If) and "__main__" in ast.dump(n.test):
            has_main, main_pytest = True, "'pytest'" in ast.dump(n)
    return "pytest" if imports_pytest or (has_tests and (not has_main or main_pytest)) else "script"


def unsafe_work_dir(work, home=None):
    """Why --work must not be used, or '' if it is fine."""
    home = os.path.realpath(home or os.path.expanduser("~"))
    w = os.path.realpath(work)
    if w == ROOT or w.startswith(ROOT + os.sep):
        return "inside the repo"
    for live in (os.path.join(home, ".scalp-app"), os.path.join(home, "Library", "Application Support")):
        if w == live or w.startswith(live + os.sep):
            return f"inside the live app folder {live}"
    if w in (home, os.sep):
        return "the home folder itself"
    return ""


# MUT_TMP_SWEEP_20261122 (DEF-085): suites leave a temp folder behind in every process, and a
# mutation run makes thousands of them — 1.59 million entries filled the Mac's disk in an hour and
# froze it. Every run now has its own TMPDIR under <work>/tmp/<module>: entries older than the
# longest suite may run are deleted while mutmut runs, the folder is emptied at the end, and the
# run pauses (resumable) when the disk falls below LOW_DISK_GB free.
LOW_DISK_GB = 2.0
SWEEP_EVERY_S = 30.0
# ── MUT_TMP_EXITS_20261228 ── (DEF-380, TD-399) "older than the longest suite may run" became 2 h 9 min for
# broker_truth on 27 Dec (KILL_GAP_TESTS tripled it), so a run in good health held 442,000 temp folders, 10 GB;
# that run was then stopped with no chance to clean up (state.json still said "running") and the 10 GB stayed.
#   · each suite now has its own temp folder, removed when the suite ends (mut_shim_suites.py); the sweeper also
#     removes at once a suite folder whose process is gone, and stops the run (resumable) over TMP_CAP_GB
#   · the folder is emptied on every way out of run_module: done, failed clean pass, exception, budget, Ctrl-C,
#     SIGTERM / SIGHUP (Stopped) — and mutmut is stopped with it, never left running without a sweeper
#   · a run empties its own module's folder first (what a kill -9 or a power cut left), and holds a lock on the
#     folder while it runs, so nothing else empties it under a live run: sweep_idle_tmp, which the weekly driver
#     calls at the start of every tick, skips a locked folder; a second run of the same module is refused (BUSY_RC)
TMP_CAP_GB = 4.0
BUSY_RC = 75
SUITE_TMP = re.compile(r"s(\d+)_")                  # mut_shim_suites._suite_tmp: s<pid of the suite's parent>_…


class Stopped(BaseException):
    """SIGTERM or SIGHUP reached the runner (a logout, a restart, a kill): stop mutmut, clean up, leave."""


def _on_signal(signum, _frame):
    raise Stopped(signum)


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:                                # not ours to signal: it is there
        return True
    return True


def lock_tmp(work, mod):
    """A lock on <work>/tmp/<mod> for as long as the returned fd is open (it goes with the process, however that
    ends). None when another process holds it, or the folder cannot be opened."""
    try:
        fd = os.open(tmp_dir(work, mod), os.O_RDONLY)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def sweep_idle_tmp(work):
    """Empty every <work>/tmp/<module> that no run holds (and the shared one when no run is going at all).
    Returns how many entries went. Never raises."""
    base, n, busy = os.path.join(work, "tmp"), 0, False
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return 0
    for name in names:
        d = os.path.join(base, name)
        if name == "_shared" or os.path.islink(d) or not os.path.isdir(d):
            continue
        fd = lock_tmp(work, name)
        if fd is None:
            busy = True
            continue
        try:
            n += sweep_tmp(d, 0)
        finally:
            os.close(fd)
    if not busy:
        n += sweep_tmp(os.path.join(base, "_shared"), 0)
    return n


def tmp_over(d, cap_gb):
    """True as soon as what `d` holds on the disk passes cap_gb (it stops counting there). Never raises."""
    cap, total, stack = cap_gb * 2**30, 0, [d]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_blocks * 512
                    except OSError:
                        continue
                    if total > cap:
                        return True
        except OSError:
            continue
    return False


def stop_group(p, grace=120):
    """Ctrl-C to mutmut and everything it started; a kill if that takes longer than `grace` seconds, or at once
    if this process is signalled again while it waits."""
    for sig, wait in ((signal.SIGINT, grace), (signal.SIGKILL, 30)):
        try:
            os.killpg(p.pid, sig)
        except OSError:
            pass
        try:
            p.wait(timeout=wait)
            return
        except BaseException:                      # too slow, or a second signal: no more patience
            continue


def tmp_dir(work, mod=None):
    d = os.path.join(work, "tmp", mod or "_shared")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:                                # a work folder that is not there yet
        pass
    return d


def sweep_tmp(d, max_age_s, now=None):
    """Delete entries of `d` last touched more than max_age_s ago (all with max_age_s=0), and at any age a
    suite's own folder (s<pid>_…) whose process is gone [MUT_TMP_EXITS_20261228]. Returns how many were
    deleted. Never raises."""
    now = time.time() if now is None else now
    n = 0
    try:
        names = os.listdir(d)
    except OSError:
        return 0
    for name in names:
        p = os.path.join(d, name)
        try:
            if max_age_s and now - os.lstat(p).st_mtime <= max_age_s:
                own = SUITE_TMP.match(name)
                if not own or pid_alive(int(own.group(1))):
                    continue
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.remove(p)
            n += 1
        except OSError:
            continue
    return n


def free_gb(path, usage=None):
    try:
        return (usage or shutil.disk_usage)(path).free / 2**30
    except OSError:
        return None


def sweep_age_s(ws):
    """Older than the longest a suite may run under the shim (suite_limit_s, no mutant active: 3 x max(180, 10 x its
    preflight time)). [KILL_GAP_TESTS_20261227]"""
    try:
        with open(os.path.join(ws, "tests", "suites.json"), encoding="utf-8") as f:
            secs = [float(s.get("secs") or 30.0) for s in json.load(f)["suites"]]
    except (OSError, ValueError, KeyError):
        secs = []
    return max([900.0] + [3 * max(180.0, 10.0 * x) + 120.0 for x in secs])


def clean_env(work, base=None, mod=None):
    env = {k: v for k, v in (base if base is not None else os.environ).items()
           if not SECRET_ENV.search(k) and not k.upper().endswith("_PROXY") and k != "PYTHONPATH"}
    env.update(HOME=os.path.join(work, "home"), SCALP_TEST_MODE="1", PYTHONDONTWRITEBYTECODE="1",
               http_proxy="http://127.0.0.1:9", https_proxy="http://127.0.0.1:9",
               HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9", NO_PROXY="",
               OBJC_DISABLE_INITIALIZE_FORK_SAFETY="YES", TZ=env.get("TZ", "Asia/Kolkata"))
    t = tmp_dir(work, mod)
    env.update(TMPDIR=t, TMP=t, TEMP=t)
    return env


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def suites_for(mod, backend=None):
    """Named suites + every backend suite that mentions the module's reach words (sorted, unique)."""
    backend = backend or BACKEND
    spec = MODULES[mod]
    rx = re.compile(spec.get("reach") or re.escape(os.path.basename(spec["file"])[:-3]))
    found = set(spec["suites"])
    for d, dirs, files in os.walk(os.path.join(backend, "app")):
        dirs[:] = sorted(x for x in dirs if x not in COPY_SKIP)
        for fn in files:
            if not (fn.startswith("test_") and fn.endswith(".py")) or ".bak-" in fn:
                continue
            rel = os.path.relpath(os.path.join(d, fn), backend).replace(os.sep, "/")
            if rel.startswith(REACH_SKIP) or rel in found:
                continue
            try:
                with open(os.path.join(d, fn), encoding="utf-8") as f:
                    if rx.search(f.read()):
                        found.add(rel)
            except OSError:
                pass
    bad = ci_lists()
    return sorted(r for r in found if os.path.exists(os.path.join(backend, r)) and r not in bad)


def inputs_sha(src, suites):
    """The module and its suites: results stand while these bytes are the same (HEAD may move)."""
    h = hashlib.sha256(sha(src).encode())
    for rel in suites:
        p = os.path.join(BACKEND, rel)
        h.update((rel + ":" + (sha(p) if os.path.exists(p) else "-")).encode())
    return h.hexdigest()


def git_head():
    try:
        return subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True,
                              timeout=20).stdout.strip() or "?"
    except (OSError, subprocess.SubprocessError):
        return "?"


def read_results(ws, rel):
    """{mutant_name: exit_code} from mutmut's .meta for one source file."""
    meta = os.path.join(ws, "mutants", rel + ".meta")
    try:
        with open(meta, encoding="utf-8") as f:
            return dict(json.load(f).get("exit_code_by_key") or {})
    except (OSError, ValueError):
        return {}


def tally(results, by_area=False):
    rows = {}
    for name, code in results.items():
        key = area_of(name) if by_area else "all"
        r = rows.setdefault(key, {"mutants": 0, "killed": 0, "survived": 0, "timeout": 0, "no tests": 0,
                                  "suspicious": 0, "not checked": 0})
        r["mutants"] += 1
        st = status_of(code)
        r[st if st in r else "suspicious"] += 1
    for r in rows.values():
        tested = r["killed"] + r["survived"] + r["timeout"]
        r["score"] = round(100.0 * (r["killed"] + r["timeout"]) / tested, 1) if tested else None
    return rows


def table(state, work):
    head = ["module", "area", "mutants", "killed", "survived", "timeout", "no tests", "suspicious",
            "not checked", "score %", "minutes", "state"]
    out = [head]
    for mod in ORDER:
        ws = os.path.join(work, mod)
        res = read_results(ws, MODULES[mod]["file"])
        st = state.get(mod, {})
        if not res:
            out.append([mod, "-", "-", "", "", "", "", "", "", "", "", st.get("status", "not run")])
            continue
        mins = f"{st.get('seconds', 0) / 60:.0f}"
        groups = [("all", tally(res)["all"])]
        if mod == "broker_truth":
            groups += sorted(tally(res, by_area=True).items())
        for area, r in groups:
            out.append([mod if area == "all" else "", area, r["mutants"], r["killed"], r["survived"],
                        r["timeout"], r["no tests"], r["suspicious"], r["not checked"],
                        "-" if r["score"] is None else r["score"],
                        mins if area == "all" else "", st.get("status", "") if area == "all" else ""])
    w = [max(len(str(r[i])) for r in out) for i in range(len(head))]
    lines = ["| " + " | ".join(str(c).ljust(w[i]) for i, c in enumerate(r)) + " |" for r in out]
    lines.insert(1, "|" + "|".join("-" * (x + 2) for x in w) + "|")
    return "\n".join(lines)


# ── workspace ────────────────────────────────────────────────────────────────
def mutmut_bin(work):
    b = os.path.join(work, ".venv", "bin", "mutmut")
    return b if os.path.exists(b) else None


def base_python(explicit=None):
    """The Python the mutation venv is built from: --python, else the app's own backend venv
    (same version as the app, 3.10 on the build Mac), else this one. mutmut 3 needs 3.10+."""
    if explicit:
        return explicit
    for c in (os.path.join(BACKEND, "venv", "bin", "python"), os.path.join(BACKEND, ".venv", "bin", "python")):
        if os.path.exists(c):
            return os.path.realpath(c)
    return sys.executable


def setup(work, python=None):
    venv = os.path.join(work, ".venv")
    if not os.path.exists(os.path.join(venv, "bin", "python")):
        py0 = base_python(python)
        v = subprocess.run([py0, "-c", "import sys;print(sys.version_info >= (3, 10))"], capture_output=True,
                           text=True).stdout.strip()
        if v != "True":
            raise SystemExit(f"{py0} is older than Python 3.10 (mutmut 3 needs 3.10+) — pass --python PATH")
        subprocess.run([py0, "-m", "venv", venv], check=True)
    py = os.path.join(venv, "bin", "python")
    subprocess.run([py, "-m", "pip", "install", "-q", "--upgrade", "pip"], check=True)
    subprocess.run([py, "-m", "pip", "install", "-q", "-r", os.path.join(BACKEND, "requirements.txt"),
                    MUTMUT_PIN, PYTEST_PIN], check=True)
    print(f"ready: {venv} ({MUTMUT_PIN}, {PYTEST_PIN})")


def _ignore(d, names):
    rel = os.path.relpath(d, BACKEND)
    return [n for n in names if n in COPY_SKIP or ".bak-" in n or n.endswith((".pyc", ".db", ".sqlite"))
            or os.path.normpath(os.path.join(rel, n)) in SKIP_REL]


def prune_skipped(ws):
    """MUT_SKIP_LOGS_20261122: drop SKIP_REL from a workspace built before the skip (and from its
    mutants/ copy). Results (*.meta) are kept, so the module still resumes."""
    freed = 0
    for rel in SKIP_REL:
        for base in (ws, os.path.join(ws, "mutants")):
            p = os.path.join(base, rel)
            if os.path.isdir(p):
                for dp, _dn, fn in os.walk(p):
                    freed += sum(os.path.getsize(os.path.join(dp, f)) for f in fn
                                 if not os.path.islink(os.path.join(dp, f)))
                shutil.rmtree(p, ignore_errors=True)
    return freed


def build_workspace(work, mod, fresh=False):
    """Copy backend/ into <work>/<mod>/ and write the mutmut config + suite shim. Returns (ws, note)."""
    spec = MODULES[mod]
    ws = os.path.join(work, mod)
    src = os.path.join(BACKEND, spec["file"])
    suites_all = suites_for(mod)
    stamp = {"sha": inputs_sha(src, suites_all), "head": git_head(), "fence": FENCE}
    stamp_f = os.path.join(ws, ".scalp_mut.json")
    old = {}
    if os.path.exists(stamp_f):
        with open(stamp_f, encoding="utf-8") as f:
            old = json.load(f)
    note = ""
    if os.path.isdir(ws) and (fresh or old.get("sha") != stamp["sha"]):
        note = "fresh" if fresh else "source changed: started again"
        shutil.rmtree(ws)
    if not os.path.isdir(ws):
        shutil.copytree(BACKEND, ws, ignore=_ignore)
        os.makedirs(os.path.join(ws, "tests"), exist_ok=True)
        shutil.copy2(os.path.join(HERE, "mut_shim_suites.py"), os.path.join(ws, "tests", "test_mut_suites.py"))
        shutil.copy2(os.path.join(HERE, "mut_shim_conftest.py"), os.path.join(ws, "tests", "conftest.py"))
        suites, dropped = [], {}
        for rel in suites_all:
            kind = suite_kind(os.path.join(ws, rel))
            if not kind:
                continue
            t0 = time.time()
            why = preflight(work, ws, rel, kind)
            if why:
                dropped[rel] = why
            else:
                suites.append({"path": rel, "kind": kind, "secs": round(time.time() - t0, 2)})
        aliases = {os.path.basename(m["file"])[:-3]: m["file"][:-3].replace("/", ".") for m in MODULES.values()}
        with open(os.path.join(ws, "tests", "suites.json"), "w", encoding="utf-8") as f:
            json.dump({"module": mod, "suites": suites, "dropped": dropped, "aliases": aliases}, f, indent=1)
        top = sorted(n for n in os.listdir(ws) if n not in ("app", "tests", "home") and not n.startswith("."))
        with open(os.path.join(ws, "pyproject.toml"), "w", encoding="utf-8") as f:
            f.write(f"# {FENCE} — generated by scripts/mutation/mutmut_run.py\n[tool.mutmut]\n"
                    f'source_paths = ["app/"]\nonly_mutate = ["{spec["file"]}"]\n'
                    f'also_copy = {json.dumps(top)}\n'
                    'pytest_add_cli_args_test_selection = ["tests/"]\n'
                    'pytest_add_cli_args = ["-p", "no:cacheprovider", "-p", "no:randomly"]\n'
                    "timeout_multiplier = 3.0\ntimeout_constant = 30.0\n")
        with open(stamp_f, "w", encoding="utf-8") as f:
            json.dump(stamp, f)
    for src, dst in (("mut_shim_suites.py", "test_mut_suites.py"), ("mut_shim_conftest.py", "conftest.py")):
        for td in (os.path.join(ws, "tests"), os.path.join(ws, "mutants", "tests")):   # MUT_TMP_EXITS_20261228: a
            if os.path.isdir(td) and sha(os.path.join(HERE, src)) != (               # resumed run gets today's shim
                    sha(os.path.join(td, dst)) if os.path.exists(os.path.join(td, dst)) else ""):
                shutil.copy2(os.path.join(HERE, src), os.path.join(td, dst))
    freed = prune_skipped(ws)
    if freed:                            # printed, not a note: a note restarts the module's state
        print(f"{mod}: removed {freed / 2**20:.1f} MB of copied app logs (results kept)", flush=True)
    os.makedirs(os.path.join(ws, "home"), exist_ok=True)
    return ws, note


def preflight(work, ws, rel, kind, timeout=600):
    """'' if the suite passes on the unmutated copy, else why it is left out (mutmut needs a green start)."""
    py = os.path.join(work, ".venv", "bin", "python")
    path = os.path.join(ws, rel)
    env = clean_env(work)
    env["PYTHONPATH"] = ws
    if kind == "pytest":
        cmd, cwd = [py, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", os.path.basename(path)], \
            os.path.dirname(path)
        env["PYTHONPATH"] = ws + os.pathsep + "."
    else:
        cmd, cwd = [py, path], ws
    own = None                                     # MUT_TMP_EXITS_20261228: gone when the suite ends, however
    try:
        own = tempfile.mkdtemp(prefix="pre_", dir=env["TMPDIR"])
        env.update(TMPDIR=own, TMP=own, TEMP=own)
    except OSError:
        pass
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return f"preflight timeout {timeout}s"
    finally:
        if own:
            shutil.rmtree(own, ignore_errors=True)
    return "" if r.returncode == 0 else f"fails unmutated (exit {r.returncode})"


# ── MUT_FLAKY_RETRY_20261126 ── (DEF-084) "Failed to run clean test" means mutmut tested NO mutant.
# survivors.txt then said "0 survivors", which reads like a perfect score; now it says what happened.
CLEAN_FAIL = "Failed to run clean test"
CLEAN_FAIL_STATUS = "FAILED: mutmut's clean test pass failed, NO mutants tested (see mutmut.log)"


def clean_test_failed(log_path, start=0) -> bool:
    """True when this run's part of mutmut.log (from byte `start`) has mutmut's clean-pass failure."""
    try:
        with open(log_path, "rb") as f:
            f.seek(start)
            return CLEAN_FAIL.encode() in f.read()
    except OSError:
        return False


def write_survivors(ws, mod, mm, env, clean_failed=False):
    rel = MODULES[mod]["file"]
    if clean_failed:
        with open(os.path.join(ws, "survivors.txt"), "w", encoding="utf-8") as f:
            f.write(f"# NO MUTANTS TESTED in {rel}: mutmut's clean test pass failed (see mutmut.log).\n"
                    f"# This is not a 0-survivor result. Rerun the module on an idle Mac.\n")
        return
    res = read_results(ws, rel)
    names = sorted(n for n, c in res.items() if status_of(c) == "survived")
    out = []
    for n in names:
        try:
            diff = subprocess.run([mm, "show", n], cwd=ws, env=env, capture_output=True, text=True,
                                  timeout=120).stdout
        except subprocess.SubprocessError:
            diff = ""
        out.append(f"## {n}  [{area_of(n) if mod == 'broker_truth' else mod}]  {survivor_line(ws, rel, diff)}"
                   f"\n{diff.strip()}\n")
    with open(os.path.join(ws, "survivors.txt"), "w", encoding="utf-8") as f:
        f.write(f"# {len(names)} survivors in {rel}\n\n" + "\n".join(out))


def survivor_line(ws, rel, diff):
    """file:line of the first changed line of a `mutmut show` diff: the hunk's unchanged context
    plus its removed lines are found in the original source (a line that repeats, like the
    three DriveResult returns, lands on the right copy)."""
    old, first = [], None
    in_hunk = False
    for ln in diff.splitlines():
        if ln.startswith("@@"):
            if in_hunk:
                break
            in_hunk = True
            continue
        if not in_hunk or ln.startswith("+"):
            continue
        if ln.startswith("-") and first is None:
            first = len(old)
        old.append(ln[1:] if ln[:1] in " -" else ln)
    if first is None:
        return rel
    try:
        with open(os.path.join(ws, rel), encoding="utf-8") as f:
            src = f.read()
    except OSError:
        return rel
    at = src.find("\n".join(old))
    if at < 0:
        at = src.find(old[first])
        return f"{rel}:{src[:at].count(chr(10)) + 1}" if at >= 0 else rel
    return f"{rel}:{src[:at].count(chr(10)) + 1 + first}"


def run_module(work, mod, jobs, budget_min, fresh, state):
    """One module's run. Returns BUSY_RC when another run of this module is going, else None. The module's temp
    folder is emptied before and after, whatever happens in between [MUT_TMP_EXITS_20261228]."""
    lock = lock_tmp(work, mod)
    if lock is None:
        print(f"{mod}: another run of this module is going in {work} — left alone", flush=True)
        return BUSY_RC
    tmp = tmp_dir(work, mod)
    try:
        n = sweep_tmp(tmp, 0)                      # what a run that was killed outright left behind
        if n:
            print(f"{mod}: removed {n} temp leftover(s) of an earlier run", flush=True)
        _run_module(work, mod, jobs, budget_min, fresh, state, tmp)
    finally:
        sweep_tmp(tmp, 0)
        sweep_tmp(tmp_dir(work), 0)                # preflight leftovers
        os.close(lock)
    return None


def _run_module(work, mod, jobs, budget_min, fresh, state, tmp):
    mm = mutmut_bin(work)
    ws, note = build_workspace(work, mod, fresh)
    sweep_tmp(tmp_dir(work), 0)                    # preflight leftovers
    env = clean_env(work, mod=mod)
    age = sweep_age_s(ws)
    st = state.setdefault(mod, {})
    if note:
        st.clear()
    st["status"] = "running"
    save_state(work, state)
    print(f"{mod}: running ({note or 'resume'}) — log {os.path.join(ws, 'mutmut.log')}", flush=True)
    t0 = time.time()
    with open(os.path.join(ws, "mutmut.log"), "a", encoding="utf-8") as log:
        log.write(f"\n==== {time.strftime('%Y-%m-%d %H:%M:%S')} {FENCE} run -j {jobs}\n")
        log.flush()
        log_start = log.tell()                     # ── MUT_FLAKY_RETRY_20261126 ── this run's part of the log
        p = subprocess.Popen([mm, "run", "--max-children", str(jobs)], cwd=ws, env=env, stdout=log,
                             stderr=subprocess.STDOUT, start_new_session=True)
        low, big = [], []
        stop = threading.Event()

        def _pause(why):
            log.write(f"\n==== {FENCE} {why} — pausing\n")
            log.flush()
            try:
                os.killpg(p.pid, signal.SIGINT)
            except OSError:
                pass

        def _sweeper():
            while not stop.wait(SWEEP_EVERY_S):
                sweep_tmp(tmp, age)
                if low or big:
                    continue
                gb = free_gb(work)
                if gb is not None and gb < LOW_DISK_GB:
                    low.append(gb)
                    _pause(f"disk low ({gb:.1f} GB free)")
                elif tmp_over(tmp, TMP_CAP_GB):    # MUT_TMP_EXITS_20261228: never again 10 GB of it
                    big.append(TMP_CAP_GB)
                    _pause(f"temp folder over {TMP_CAP_GB:g} GB")
        threading.Thread(target=_sweeper, daemon=True, name="mut-tmp-sweep").start()
        try:
            p.wait(timeout=budget_min * 60 if budget_min else None)
            st["status"] = "done" if p.returncode == 0 else f"mutmut exit {p.returncode} (see log)"
            if low:
                st["status"] = (f"paused (disk low: {low[0]:.1f} GB free) — free space, then rerun "
                                "to resume")
            if big:
                st["status"] = f"paused (temp folder over {big[0]:g} GB) — rerun to resume"
        except subprocess.TimeoutExpired:
            stop_group(p)
            st["status"] = "paused (budget) — rerun to resume"
        except (KeyboardInterrupt, Stopped) as e:
            stop_group(p, 120 if isinstance(e, KeyboardInterrupt) else 10)
            st["status"] = ("paused (Ctrl-C)" if isinstance(e, KeyboardInterrupt) else "stopped (signal)") \
                + " — rerun to resume"
            st["seconds"] = st.get("seconds", 0) + (time.time() - t0)
            save_state(work, state)
            raise
        except BaseException:                      # anything else: mutmut never runs on without its sweeper
            stop_group(p, 10)
            st["status"] = "stopped (runner error) — rerun to resume"
            save_state(work, state)
            raise
        finally:
            stop.set()
            sweep_tmp(tmp, 0)
    st["seconds"] = st.get("seconds", 0) + (time.time() - t0)
    clean_failed = clean_test_failed(os.path.join(ws, "mutmut.log"), log_start)   # ── MUT_FLAKY_RETRY_20261126 ──
    if clean_failed:
        st["status"] = CLEAN_FAIL_STATUS
    save_state(work, state)                        # before the survivors: a failure there keeps the status
    write_survivors(ws, mod, mm, env, clean_failed=clean_failed)


def load_state(work):
    try:
        with open(os.path.join(work, "state.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(work, state):
    tmp = os.path.join(work, "state.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, os.path.join(work, "state.json"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="mutmut 3 on the safety-critical modules (TD-043)")
    ap.add_argument("modules", nargs="*", help=f"default: all ({', '.join(ORDER)})")
    ap.add_argument("--work", default=os.path.expanduser("~/scalp-mutation"))
    ap.add_argument("-j", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--budget-min", type=float, default=0)
    ap.add_argument("--setup", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--python", help="with --setup: the Python to build the venv from (3.10+)")
    a = ap.parse_args(argv)
    bad = [m for m in a.modules if m not in MODULES]
    if bad:
        print(f"unknown module(s): {', '.join(bad)} — choose from {', '.join(ORDER)}", file=sys.stderr)
        return 2
    if a.list:
        for m in ORDER:
            print(f"{m}: backend/{MODULES[m]['file']}\n    " + "\n    ".join(suites_for(m)))
        return 0
    work = os.path.abspath(os.path.expanduser(a.work))
    why = unsafe_work_dir(work)
    if why:
        print(f"refusing --work {work}: {why}", file=sys.stderr)
        return 2
    os.makedirs(work, exist_ok=True)
    if a.setup:
        setup(work, a.python)
        return 0
    state = load_state(work)
    rc = 0
    if not a.summary:
        if not mutmut_bin(work):
            print(f"no mutmut in {work}/.venv — run once (online): python3 {sys.argv[0]} --setup",
                  file=sys.stderr)
            return 2
        if platform.system() == "Darwin" and shutil.which("caffeinate") and not os.environ.get("MUT_CAFFEINATED"):
            # keep the Mac awake for the run. MUT_TMP_EXITS_20261228: a helper that leaves with this process, where
            # this process used to become caffeinate's child — a SIGTERM then reached caffeinate alone, and the
            # runner and mutmut ran on
            os.environ["MUT_CAFFEINATED"] = "1"
            try:
                subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGTERM, signal.SIGHUP):
                signal.signal(sig, _on_signal)
        for mod in a.modules or ORDER:
            try:
                if run_module(work, mod, a.j, a.budget_min, a.fresh, state) == BUSY_RC:
                    rc = BUSY_RC
            except KeyboardInterrupt:
                break
            except Stopped as e:
                print(f"{mod}: stopped by signal {e.args[0]} — temp folder emptied, rerun to resume", flush=True)
                rc = 128 + int(e.args[0])
                break
    t = table(state, work)
    with open(os.path.join(work, "SUMMARY.md"), "w", encoding="utf-8") as f:
        f.write(f"# Mutation summary ({FENCE}) {time.strftime('%Y-%m-%d %H:%M')} — repo {git_head()[:10]}\n\n"
                + t + "\n")
    print(t)
    return rc


if __name__ == "__main__":
    sys.exit(main())
