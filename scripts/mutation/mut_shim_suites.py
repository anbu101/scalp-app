# test_mut_suites.py for a mutation workspace — ── MUTMUT_20261117 ── (TD-043)
# Copied into <work>/<module>/tests/ by scripts/mutation/mutmut_run.py.
#
# The repo's suites are standalone scripts (exit code), and a few are pytest
# files. mutmut 3 drives pytest in-process, so each suite becomes one pytest
# test here. Each suite runs in a FORK of this process: suites monkeypatch
# time.sleep, module globals, sys.modules and env, and a fork throws all of
# that away (one process per suite, as scripts/run_suites.py does), while the
# fork still inherits mutmut's active mutant. mutmut's trampoline hits made in
# the fork are sent back over a pipe, so mutmut still learns which suite
# reaches which function and reruns only those suites per mutant.
#   script suite  runpy as __main__, cwd = backend root, its folder on sys.path
#   pytest suite  nested pytest.main on that one file, cwd = its folder
# A bare `import kill_switch` (a suite next to its module) is loaded from the
# mutated file under its package name, or mutmut would never see the hit.
# The fork exits as soon as this process is gone (a mutmut timeout kills it),
# and is killed after max(180 s, 10 × its clean run time) [WEEKLY_JOBS_PRIORITY_20261206: was 60 s] — a mutant that makes
# an exit loop spin (sleeps, never returns) fails its suite in a minute or two,
# not after mutmut's own whole-test-set timeout.
# With no mutant active there is no such loop, only a busy Mac: three times that. [KILL_GAP_TESTS_20261227]
import importlib.abc
import importlib.util
import json
import os
import runpy
import select
import shutil
import signal
import sys
import tempfile
import threading
import time
import traceback

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)          # the workspace root (= mutants/ while mutmut runs)
with open(os.path.join(HERE, "suites.json"), encoding="utf-8") as _f:
    CFG = json.load(_f)


class _Alias(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, aliases, root):
        self.aliases, self.root = aliases, root

    def find_spec(self, name, path=None, target=None):
        dotted = self.aliases.get(name)
        if not dotted:
            return None
        file = os.path.join(self.root, *dotted.split(".")) + ".py"
        return importlib.util.spec_from_file_location(name, file, loader=self)

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        dotted = self.aliases[module.__spec__.name]
        module.__name__ = dotted                   # functions get __module__ = package name
        sys.modules.setdefault(dotted, module)
        with open(module.__file__, encoding="utf-8") as f:
            code = compile(f.read(), module.__file__, "exec")
        exec(code, module.__dict__)


def _exit_code(e):
    if e.code is None:
        return 0
    return e.code if isinstance(e.code, int) else 1


def _mutmut_state():
    try:
        from mutmut.state import state
        return state()
    except Exception:                               # not under mutmut (a plain pytest run)
        return None


def _orphan_watch(parent):
    while True:
        if os.getppid() != parent:
            os._exit(3)
        time.sleep(0.5)


def _child(rel, kind, root):
    sys.meta_path.insert(0, _Alias(CFG.get("aliases", {}), root))
    os.environ["SCALP_TEST_MODE"] = "1"
    path = os.path.join(root, rel)
    folder = os.path.dirname(path)
    sys.path[:0] = [folder, root]
    if kind == "pytest":
        os.chdir(folder)
        return int(pytest.main([path, "-q", "-x", "-p", "no:cacheprovider", "-p", "no:randomly",
                                "--rootdir", folder, "--import-mode=prepend"]))
    os.chdir(root)
    sys.argv = [path]
    try:
        runpy.run_path(path, run_name="__main__")
        return 0
    except SystemExit as e:
        return _exit_code(e)


# ── MUT_TMP_EXITS_20261228 ── (DEF-380) every suite leaves temp folders behind, and the run's sweeper may only delete
# what is older than the longest a suite may run: 2 h 9 min for broker_truth, so on 27 Dec its run held 442,000
# folders, 10 GB, and they stayed when it was stopped. Each suite's fork now gets a temp folder of its own, named
# after THIS process (s<pid>_…), and it is removed the moment the fork ends or is killed. If this process is killed
# first, the sweeper sees that the pid in the name is gone and removes the folder within the minute.
def _suite_tmp():
    base = os.environ.get("TMPDIR") or ""
    if not os.path.isdir(base):
        return None
    try:
        return tempfile.mkdtemp(prefix=f"s{os.getpid()}_", dir=base)
    except OSError:
        return None


def run_suite(rel, kind, root=ROOT, limit_s=None):
    own_tmp = _suite_tmp()
    try:
        return _run_suite(rel, kind, root, limit_s, own_tmp)
    finally:
        if own_tmp:
            shutil.rmtree(own_tmp, ignore_errors=True)


def _run_suite(rel, kind, root, limit_s, own_tmp):
    st = _mutmut_state()
    seen = set(st._stats) if st is not None else set()
    r, w = os.pipe()
    sys.stdout.flush()
    sys.stderr.flush()
    pid = os.fork()
    if pid == 0:                                    # ── the suite's own process
        os.close(r)
        if own_tmp:                                  # MUT_TMP_EXITS_20261228
            os.environ.update(TMPDIR=own_tmp, TMP=own_tmp, TEMP=own_tmp)
            tempfile.tempdir = None
        threading.Thread(target=_orphan_watch, args=(os.getppid(),), daemon=True).start()
        rc = 1
        try:
            rc = _child(rel, kind, root)
        except BaseException:
            traceback.print_exc()
            rc = 1
        out = {"rc": rc}
        if st is not None:
            out["hits"] = sorted(set(st._stats) - seen)
            out["deps"] = {k: sorted(v) for k, v in getattr(st, "function_dependencies", {}).items()}
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        data = json.dumps(out).encode()
        while data:
            data = data[os.write(w, data):]
        os._exit(0)
    os.close(w)
    chunks, end = [], (time.time() + limit_s) if limit_s else None
    while True:
        left = None if end is None else end - time.time()
        if left is not None and left <= 0:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(r)
            print(f"[MUTMUT_20261117] {rel}: no result after {limit_s:.0f}s — killed (counts as caught)")
            return 124
        ready, _, _ = select.select([r], [], [], left)
        if not ready:
            continue
        b = os.read(r, 1 << 16)
        if not b:
            break
        chunks.append(b)
    os.close(r)
    _, status = os.waitpid(pid, 0)
    try:
        out = json.loads(b"".join(chunks).decode() or "{}")
    except ValueError:
        out = {}
    if st is not None:
        st._stats.update(out.get("hits", []))
        deps = getattr(st, "function_dependencies", None)
        if deps is not None:
            for k, v in out.get("deps", {}).items():
                deps.setdefault(k, set()).update(v)
    if "rc" not in out:                              # the fork died (signal / os._exit)
        return 128 + (os.WTERMSIG(status) if os.WIFSIGNALED(status) else 1)
    return out["rc"]


# ── MUT_FLAKY_RETRY_20261126 ── (DEF-084) a suite whose fork failed while NO mutant was active
# (mutmut's clean pass "" or its stats pass "stats") is run once more. On 22 Nov one fork died
# importing numpy ('Could not parse python long as longdouble', intermittent, worse under load)
# and the whole broker_truth run ended at "Failed to run clean test" with nothing tested. A real
# failure fails twice; a mutant run ("<module>__mutmut_<n>") and the forced-fail check ("fail")
# are never retried, so a killed mutant is never hidden.
def _no_mutant_active() -> bool:
    try:
        from mutmut.mutation.trampoline import get_mutant_under_test
        name = get_mutant_under_test()
    except Exception:
        name = os.environ.get("MUTANT_UNDER_TEST", "")
    return name in ("", "stats")


# ── KILL_GAP_TESTS_20261227 ── (DEF-332) on 27 Dec a busy disk made a 100 s suite run past 1,000 s in the clean pass,
# twice, and broker_truth went unscored
def suite_limit_s(secs) -> float:
    return max(180.0, 10.0 * secs) * (3 if _no_mutant_active() else 1)


@pytest.mark.parametrize("rel,kind,secs", [(s["path"], s["kind"], s.get("secs", 30.0)) for s in CFG["suites"]],
                         ids=[s["path"].replace("/", "__") for s in CFG["suites"]])
def test_suite(rel, kind, secs):
    rc = run_suite(rel, kind, limit_s=suite_limit_s(secs))
    if rc != 0 and _no_mutant_active():
        print(f"[MUT_FLAKY_RETRY_20261126] {rel}: exited {rc} with no mutant active (clean / stats pass) "
              f"— running it once more", flush=True)
        rc = run_suite(rel, kind, limit_s=suite_limit_s(secs))
    assert rc == 0, f"{rel} exited {rc}"
