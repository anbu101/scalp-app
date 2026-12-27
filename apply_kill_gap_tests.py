#!/usr/bin/env python3
# =====================================================================
#  apply_kill_gap_tests.py  —  fence KILL_GAP_TESTS_20261227
#  (on top of ACCOUNT_GUARD_20261224 and MUT_ALERT_WORDS_20261227; TD-379 / DEF-331, TD-372 / DEF-332)
#
#  27 Dec 2026, mutation run of the KILL code: 67 of 1,298 planted mistakes went unnoticed. 52 of them
#  are real test gaps (the other 15 change nothing anyone can see). The run of broker_truth stopped
#  before the first mistake: with the Mac busy, one slow suite ran past the time limit that is there
#  for mistakes which make a loop spin, although no mistake was planted yet.
#  Changes (tests and tooling only, no app code):
#    backend/app/execution/test_kill_switch_adapters.py   TC-ACCG-0298 to 0307
#    scripts/mutation/mut_shim_suites.py     three times the time limit while no mistake is planted
#    scripts/mutation/mutmut_run.py          a suite's temp files are kept as long as it may run
#    scripts/mutation/test_mutmut_run.py     TC-MUT-0031; TC-MUT-0012 with the new age
#  The desktop/src-tauri/backend build copy of the backend test is written too, when it exists.
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_kill_gap_tests.py
#  Undo:                  python3 apply_kill_gap_tests.py --rollback
# =====================================================================
import os, shutil, subprocess, sys, tempfile

FENCE = "KILL_GAP_TESTS_20261227"
PARENTS = [("backend/app/execution/test_kill_switch_adapters.py", "ACCOUNT_GUARD_20261224"),
           ("scripts/mutation/mutmut_run.py", "MUT_ALERT_WORDS_20261227")]
BAK = ".bak-" + FENCE

KA = "backend/app/execution/test_kill_switch_adapters.py"
KA_OLD = 'if __name__ == "__main__":\n'
KA_NEW = '''# ── KILL_GAP_TESTS_20261227 BEGIN ── (TD-379) mistakes the mutation run of 27 Dec 2026 planted and no test noticed
class _Looks:
    """kill_check.py as it is for KILL, writing down which strategy each look was asked about."""
    NAMES = ("before", "entry_running", "push", "open_text", "closed_text", "watched", "unwatched", "ended", "left")

    def __init__(self, monkeypatch, **says):
        self.asked = []
        for n in self.NAMES:
            monkeypatch.setattr(_kc, n, self._look(n, says.get(n, getattr(_kc, n))))

    def _look(self, name, fn):
        return lambda sid: (self.asked.append((name, sid)), fn(sid))[1]


def test_accg_0298_every_look_is_about_the_killed_strategy(monkeypatch):
    """TC-ACCG-0298: a fault in a look is swallowed, so a look at the wrong strategy would pass unseen."""
    looks = _Looks(monkeypatch)
    _stuck_then(flat_after_polls=20)
    SPAWNED[0]()                                        # the watch sees it flat, and looks at the broker too
    assert CFG["SCALP_V1"]["trade_execution_mode"] == "PAPER"
    assert {sid for _, sid in looks.asked} == {"SCALP_V1"}
    assert {n for n, _ in looks.asked} == set(looks.NAMES)
    assert not any("CHECK_ERR" in a for a in AUDIT)


def test_accg_0299_the_alert_for_what_is_left_at_the_broker():
    """TC-ACCG-0299: the bell gets the same words as the phone, as an error of that strategy; from the watch as well."""
    a, b = "Still open at the broker: SELL 65 N24000CE.", "A stop order (GTT) for N24000CE is still active."
    text = f"SCALP_V1 KILL: its trades are closed, but look in Kite now. {a} {b}"
    alert = ("KILL_SWITCH", text, {"severity": "error", "strategy_id": "SCALP_V1"})
    LEFT["SCALP_V1"] = {"left": [a, b]}
    _steps("SCALP_V1")
    KS.kill("SCALP_V1")
    assert TG[-1] == {"message": text, "severity": "error"} and ALERTS[-1] == alert
    _stuck_then(flat_after_polls=20)
    SPAWNED[0]()
    assert TG == [{"message": text, "severity": "error"}] and ALERTS[-1] == alert


def test_accg_0300_closed_at_the_broker_but_not_booked(monkeypatch):
    """TC-ACCG-0300: nothing is open at the broker any more: the message warns against closing it a second time."""
    told = "BUY 65 N24000CE: closed at the broker. Look in Kite, and do not close it a second time."
    _Looks(monkeypatch, open_text=lambda sid: "", closed_text=lambda sid: told)
    PRE["TMA_V1"] = {"texts": ["The entry order SELL 65 N24100CE still waits at the broker."]}
    BOOK["TMA_V1"] = 1                                  # and the strategy is not running
    _live("TMA_V1")
    res = KS.kill("TMA_V1")
    assert res["not_running"] is True and told in res["detail"]
    assert TG[-1]["message"].endswith(f" {PRE['TMA_V1']['texts'][0]} {told}")
    assert "Still open:" not in TG[-1]["message"] and not any("Still open:" in d for d in res["detail"])


@pytest.mark.parametrize("sid,book", [("TMA_V1", 1), ("SCALP_V1", 0)])
def test_accg_0301_the_texts_cannot_be_made(monkeypatch, sid, book):
    """TC-ACCG-0301: no word on what is open: the KILL still reports, watches and gives its lock back, and makes nothing up."""
    def boom(_):
        raise RuntimeError("db locked")
    _Looks(monkeypatch, open_text=boom, closed_text=boom)
    if book:
        BOOK[sid] = book                                # not running, a leg in the book
        end = f". {KS.NOT_RUNNING}"
    else:
        KS.register_adapter(sid, _adapter(closed=1, remaining=1), verify=lambda: 1)
        end = ". Check Kite, then retry KILL."
    _live(sid)
    res = KS.kill(sid)
    assert res["ok"] is False and res["remaining"] == 1 and len(SPAWNED) == 1 and not KS._LOCKS[sid].locked()
    assert TG[-1]["message"].endswith(end)
    assert res["detail"] == (["manager not running", KS.NOT_RUNNING] if book else []) + [res["detail"][-1]]
    assert res["detail"][-1].startswith("watching: ")


@pytest.mark.parametrize("sid", ["BB_V1", "BB_V2", "HA_V1", "SCALP_V3", "SCALP_V5"])
def test_accg_0302_not_running_says_close_it_in_kite(sid):
    """TC-ACCG-0302: no engine and a LIVE leg in the book: phone, bell and page say that only Kite can close it."""
    DB_OPEN[sid] = BOOK[sid] = 1
    OPEN.update({"SCALP_V3": {"v3": 1}, "SCALP_V5": {"v5": 1}}.get(sid, {}))
    _live(sid)
    res = KS.kill(sid)
    assert res["ok"] is False and res["remaining"] == 1 and res["not_running"] is True
    assert KS.NOT_RUNNING in res["detail"] and f". {KS.NOT_RUNNING}" in TG[-1]["message"]
    assert "retry KILL" not in TG[-1]["message"]
    assert ALERTS[-1][1] == f"{sid}: KILL INCOMPLETE — 1 still open; mode NOT flipped. {KS.NOT_RUNNING}"
    DB_OPEN.clear(); OPEN.update(v3=0, v5=0); BOOK[sid] = 0
    res = KS.kill(sid)                                  # nothing open: an ordinary KILL
    assert res["ok"] is True and "not_running" not in res


@pytest.mark.parametrize("sid", ["BRK_V1", "ORB_V1", "EMC_V1"])
def test_accg_0303_flat_in_memory_open_in_the_book(sid):
    """TC-ACCG-0303: after a restart that lost the trade, a KILL must not call it flat and switch to PAPER."""
    _set_runtime(sid, types.SimpleNamespace(pos=None))
    BOOK[sid] = 1
    assert KS._verify(sid) == 1
    KS.register_adapter(sid, lambda: 0)                 # its kill_all() closed nothing
    _live(sid)
    res = KS.kill(sid)
    assert res["ok"] is False and res["remaining"] == 1 and CFG[sid]["trade_execution_mode"] == "LIVE"
    BOOK[sid] = 0
    assert KS.kill(sid)["ok"] is True and CFG[sid]["trade_execution_mode"] == "PAPER"


def test_accg_0304_tigris_with_an_unreadable_book():
    """TC-ACCG-0304: Tigris is not running and the trade book cannot be read: that is not flat."""
    DB_RAISE.add("TSG_V1")
    assert KS._VERIFIERS["TSG_V1"]() == -1
    KS.register_adapter("TSG_V1", lambda: 0)
    _live("TSG_V1")
    res = KS.kill("TSG_V1")
    assert res["ok"] is False and res["remaining"] == -1 and CFG["TSG_V1"]["trade_execution_mode"] == "LIVE"


def test_accg_0305_the_book_fails(monkeypatch):
    """TC-ACCG-0305: a book that fails is -1 (cannot tell), never a number of legs; one leg needs no wait for a fill."""
    BOOK["VET_V1"] = 1
    assert KS._not_running("VET_V1")["no_settle"] is True
    BOOK["VET_V1"] = None
    assert KS._book_left("VET_V1") == -1 and AUDIT == []

    def boom(sid):
        raise RuntimeError("db locked")
    monkeypatch.setattr(sys.modules["app.execution.strategy_executor"], "open_live_rows", boom)
    assert KS._book_left("VET_V1") == -1
    assert AUDIT == ["[KILL][VET_V1][DB_CHECK_ERR] RuntimeError('db locked')"]


def test_accg_0306_an_idle_strategy_waits_for_no_fill():
    """TC-ACCG-0306: nothing was open and nothing closed: flat at once, with no word about a last exit that filled."""
    _live("VET_V1")
    MGR["VET_V1"] = _GroupMgr("pos", opened=False)
    res = KS.kill("VET_V1")
    assert res["ok"] is True and res["closed"] == 0 and res["detail"] == []


def test_accg_0307_a_second_press_does_not_replace_the_report():
    """TC-ACCG-0307: a press while a KILL runs, or for a strategy that does not exist, is not kept as "the last KILL"."""
    KS._REPORTS.clear()
    _live("SCALP_V1")
    KS._LOCKS["SCALP_V1"].acquire()
    try:
        assert KS.kill("SCALP_V1")["error"] == "IN_FLIGHT"
    finally:
        KS._LOCKS["SCALP_V1"].release()
    assert KS.kill("NOPE_V1")["error"] == "UNKNOWN_STRATEGY"
    assert KS._REPORTS == {} and KS.report("SCALP_V1") is None
    seen = []
    KS.register_adapter("SCALP_V1", lambda: (seen.append("SCALP_V1" in KS._REPORTS), 1)[1], verify=lambda: 0)
    KS.kill("SCALP_V1")
    _live("SCALP_V1")
    KS.kill("SCALP_V1")                                 # the report of the first one is gone while the second runs
    assert seen == [False, False]
# ── KILL_GAP_TESTS_20261227 END ──


''' + KA_OLD

SH = "scripts/mutation/mut_shim_suites.py"
SH_DOC = "# not after mutmut's own whole-test-set timeout.\n"
SH_DOC_NEW = SH_DOC + f"# With no mutant active there is no such loop, only a busy Mac: three times that. [{FENCE}]\n"
SH_DEF = '@pytest.mark.parametrize("rel,kind,secs", ['
SH_DEF_NEW = f'''# ── {FENCE} ── (DEF-332) on 27 Dec a busy disk made a 100 s suite run past 1,000 s in the clean pass,
# twice, and broker_truth went unscored
def suite_limit_s(secs) -> float:
    return max(180.0, 10.0 * secs) * (3 if _no_mutant_active() else 1)


''' + SH_DEF
SH_A = "    rc = run_suite(rel, kind, limit_s=max(180.0, 10.0 * secs))\n    if rc != 0"
SH_B = "        rc = run_suite(rel, kind, limit_s=max(180.0, 10.0 * secs))\n    assert rc == 0"
LIM = ("max(180.0, 10.0 * secs)", "suite_limit_s(secs)")

RUN = "scripts/mutation/mutmut_run.py"
RUN_A = '''    """Older than the longest a suite may run under the shim (max(180, 10 x its preflight time))."""'''
RUN_A_NEW = f'''    """Older than the longest a suite may run under the shim (suite_limit_s, no mutant active: 3 x max(180, 10 x its
    preflight time)). [{FENCE}]"""'''
RUN_B = "    return max([900.0] + [max(180.0, 10.0 * x) + 120.0 for x in secs])\n"
RUN_B_NEW = "    return max([900.0] + [3 * max(180.0, 10.0 * x) + 120.0 for x in secs])\n"

TR = "scripts/mutation/test_mutmut_run.py"
TR_A = "sweep age: 900 s, or longer than the slowest suite may run (10 x 100 s + 120)"
TR_A_NEW = "sweep age: 900 s, or longer than the slowest suite may run (3 x 10 x 100 s + 120)"
TR_B = '''chk("TC-MUT-0012", "…a 100 s suite makes it 1120 s", R.sweep_age_s(ws3) == 1120.0, R.sweep_age_s(ws3))'''
TR_B_NEW = '''chk("TC-MUT-0012", "…a 100 s suite makes it 3120 s", R.sweep_age_s(ws3) == 3120.0, R.sweep_age_s(ws3))'''
TR_C = "shutil.rmtree(os.path.dirname(_lg), ignore_errors=True)\n"
TR_C_NEW = f'''# ── {FENCE} ── (DEF-332)
_lim = {{}}
for name in ("", "stats", "app.pkg.mod.x_f__mutmut_1"):
    pr = subprocess.run([sys.executable, "-c", "import sys;sys.path.insert(0,%r);import test_mut_suites as S\\n"
                         "S.run_suite=lambda rel,kind,limit_s:print('limit',limit_s) or 0\\n"
                         "f=getattr(S.test_suite,'__wrapped__',S.test_suite)\\nf('a','script',1.0);f('a','script',100.0)"
                         % os.path.join(ws, "tests")], capture_output=True, text=True, timeout=60,
                        env=dict(os.environ, MUTANT_UNDER_TEST=name))
    _lim[name or "clean"] = pr.stdout.split()[1::2] or pr.stderr[-300:]
chk("TC-MUT-0031", "a suite's time limit is 180 s or 10 x its own time with a mutant, and three times that in the clean and "
    "stats passes, where only a busy Mac can make it late",
    _lim == {{"clean": ["540.0", "3000.0"], "stats": ["540.0", "3000.0"], "app.pkg.mod.x_f__mutmut_1": ["180.0", "1000.0"]}}, _lim)
''' + TR_C
EDITS = [(KA, [(KA_OLD, KA_NEW)]),
         (SH, [(SH_DOC, SH_DOC_NEW), (SH_DEF, SH_DEF_NEW), (SH_A, SH_A.replace(*LIM)), (SH_B, SH_B.replace(*LIM))]),
         (RUN, [(RUN_A, RUN_A_NEW), (RUN_B, RUN_B_NEW)]),
         (TR, [(TR_A, TR_A_NEW), (TR_B, TR_B_NEW), (TR_C, TR_C_NEW)])]
SUITES = [KA, TR]


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
unknown = [a for i, a in enumerate(args) if a not in ("--rollback", "--repo") and not (i and args[i - 1] == "--repo")]
if unknown or args[-1:] == ["--repo"]:
    die(f"unknown or incomplete option {unknown or args} (only --rollback and --repo DIR)")
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isfile(os.path.join(repo, *RUN.split("/"))):
    die(f"{repo} is not the scalp-app repo")
say(f"repo: {repo}\nfence: {FENCE}")


def P(rel):
    return os.path.join(repo, *rel.split("/"))


def read(rel):
    with open(P(rel), encoding="utf-8") as f:
        return f.read()


ALL = [r for r, _e in EDITS] + ["desktop/src-tauri/" + r for r in (KA,)]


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

for rel, fence in PARENTS:
    if not os.path.isfile(P(rel)) or fence not in read(rel):
        die(f"{rel} lacks {fence} — pull main first")
done = [FENCE in read(r) for r, _e in EDITS]
if all(done):
    say("already applied — nothing to do")
    sys.exit(0)
if any(done):
    die("partly applied: " + ", ".join(r for (r, _e), d in zip(EDITS, done) if d) + " — run --rollback first")
st = subprocess.run(["git", "status", "--porcelain", "--"] + [r for r, _e in EDITS], cwd=repo,
                    capture_output=True, text=True)
if st.returncode or st.stdout.strip():
    die("target(s) modified (git status):\n" + st.stdout + st.stderr)
texts = {}
for rel, pairs in EDITS:
    t = read(rel)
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

home = tempfile.mkdtemp(prefix="apply_kill_gap_tests_home_")
env = dict(os.environ, HOME=home, TMPDIR=os.path.join(home, "tmp"))
os.makedirs(env["TMPDIR"], exist_ok=True)
r = subprocess.run([sys.executable, "scripts/run_suites.py"] + SUITES, cwd=repo, env=env, capture_output=True, text=True)
tail = (r.stdout + r.stderr).strip().splitlines()[-8:]
shutil.rmtree(home, ignore_errors=True)
say("  tests: " + ("ok" if r.returncode == 0 else "FAILED") + "\n    " + "\n    ".join(tail))
if r.returncode != 0:
    say("✗ rolling back")
    restore()
    sys.exit(1)
say(f"\n✓ done. Delete the {BAK} files after committing (pre-commit forbids them).")
