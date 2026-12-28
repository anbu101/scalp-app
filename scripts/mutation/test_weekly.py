#!/usr/bin/env python3
# scripts/mutation/test_weekly.py — ── WEEKLY_MUTATION_20261128 ── (TD-133) TC-MUT-0016…0022
# ── WEEKLY_RESUME_20261220 ── (TD-307 / DEF-226) TC-MUT-0023…0029: the resumable run (tick)
# ── MUT_TMP_EXITS_20261228 ── (DEF-380) TC-MUT-0040, 0041: temp leftovers swept first; a busy module is waited for
#
# Checks the weekly mutation job without mutmut: reading SUMMARY.md and
# survivors.txt, the comparison with last week, a whole run with a fake runner
# (snapshot, report, latest, pruning, exit code) and the launchd plist. Every
# folder is a temp one and HOME is a temp one: the real ~/scalp-mutation and
# ~/Library/LaunchAgents are never read or written.
#   python3 scripts/mutation/test_weekly.py     (stdlib only; exit 1 on any failure)
import ast
import importlib.util
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="weekly_mut_t_")
os.environ["HOME"] = os.path.join(TMP, "home")          # CL-22: never the real HOME
os.makedirs(os.environ["HOME"])
F = 0


def chk(tc, msg, ok, info=""):
    global F
    print(("  ok   " if ok else "  FAIL ") + f"{tc} {msg}" + ("" if ok else f"  -> {info}"))
    F += 0 if ok else 1


spec = importlib.util.spec_from_file_location("weekly_t", os.path.join(HERE, "weekly.py"))
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)

SUMMARY = """# Mutation summary (MUTMUT_20261117) 2026-11-26 23:47 — repo f7672dcd3e

| module            | area         | mutants | killed | survived | timeout | no tests | suspicious | not checked | score % | minutes | state |
|-------------------|--------------|---------|--------|----------|---------|----------|------------|-------------|---------|---------|-------|
| broker_truth      | all          | 1717    | 1488   | 221      | 0       | 8        | 0          | 0           | 87.1    | 70      | done  |
|                   | blind stop   | 311     | 297    | 14       | 0       | 0        | 0          | 0           | 95.5    |         |       |
| exit_order_driver | all          | 406     | 394    | 12       | 0       | 0        | 0          | 0           | 97.0    | 9       | done  |
"""


def surv(entries):
    """survivors.txt text: entries = [(mutant name, line no, old line, new line)]"""
    out = [f"# {len(entries)} survivors in app/execution/exit_order_driver.py", ""]
    for name, ln, old, new in entries:
        out += [f"## app.execution.exit_order_driver.{name}  [exit_order_driver]  app/execution/exit_order_driver.py:{ln}",
                f"# app.execution.exit_order_driver.{name}: survived",
                "--- app/execution/exit_order_driver.py", "+++ app/execution/exit_order_driver.py",
                "@@ -1,2 +1,2 @@", " def _tick(x):", f"-{old}", f"+{new}", ""]
    return "\n".join(out)


# ── TC-MUT-0016 SUMMARY.md table ────────────────────────────────────
rows = W.parse_summary(SUMMARY)
alls = [r for r in rows if r["area"] == "all"]
sub = [r for r in rows if r["area"] == "blind stop"]
chk("TC-MUT-0016", "SUMMARY.md: one row per module and area, numbers read, a sub-area row keeps its module",
    len(rows) == 3 and [r["module"] for r in alls] == ["broker_truth", "exit_order_driver"]
    and alls[0]["survived"] == 221 and alls[0]["score"] == 87.1 and alls[0]["state"] == "done"
    and sub and sub[0]["module"] == "broker_truth" and sub[0]["minutes"] is None, rows)

# ── TC-MUT-0017 survivor keys ignore mutant numbers and line numbers ─
a = W.survivor_keys(surv([("x__tick__mutmut_8", 60, "return round(x, 2)", "return round(x, 3)"),
                          ("x__tick__mutmut_9", 61, "y = 1", "y = 2")]))
b = W.survivor_keys(surv([("x__tick__mutmut_12", 75, "return round(x, 2)", "return round(x, 3)"),
                          ("x__tick__mutmut_13", 76, "y = 1", "y = 2")]))
chk("TC-MUT-0017", "a survivor's key is its file, function and changed line: renumbered mutants and moved "
    "lines keep their keys", a == b and len(a) == 2 and "x__tick" in a[0] and "60" not in a[0]
    and "+return round(x, 3)" in a[0], (a, b))

# ── TC-MUT-0018 comparison with the week before ─────────────────────
k_old = W.survivor_keys(surv([("x__tick__mutmut_1", 1, "a = 1", "a = 2"), ("x__tick__mutmut_2", 2, "b = 1", "b = 2")]))
k_new = W.survivor_keys(surv([("x__tick__mutmut_1", 1, "a = 1", "a = 2"), ("x__tick__mutmut_3", 3, "c = 1", "c = 2"),
                              ("x__tick__mutmut_4", 4, "c = 1", "c = 2")]))
prev = {"rows": [{"module": "m", "area": "all", "score": 90.0, "survived": 2},
                 {"module": "gone_mod", "area": "all", "score": 50.0, "survived": 9}],
        "survivor_keys": {"m": k_old}}
cur = {"rows": [{"module": "m", "area": "all", "score": 85.5, "survived": 3},
                {"module": "fresh_mod", "area": "all", "score": 70.0, "survived": 1}],
       "survivor_keys": {"m": k_new}}
c = W.compare(cur, prev)
chk("TC-MUT-0018", "compare: score change, new survivors counted (two alike count twice), gone ones, "
    "a new module and one missing from this run",
    c["m"]["delta"] == -4.5 and len(c["m"]["new"]) == 2 and c["m"]["gone"] == 1 and not c["m"]["new_module"]
    and c["fresh_mod"]["new_module"] and c["gone_mod"].get("missing"), c)
chk("TC-MUT-0018", "compare: the first run has nothing to compare with", W.compare(cur, None) is None)

# ── TC-MUT-0019 a whole run with a fake runner ───────────────────────
work, out = os.path.join(TMP, "work"), os.path.join(TMP, "out")
os.makedirs(os.path.join(work, "exit_order_driver"))
fake = os.path.join(TMP, "fake_runner.py")
with open(fake, "w") as f:
    f.write("import json, os, sys\n"
            "a = sys.argv[1:]\n"
            "w = a[a.index('--work') + 1]\n"
            "open(os.path.join(os.path.dirname(w), 'argv.json'), 'w').write(json.dumps(a))\n"
            "rc = int(os.environ.get('FAKE_RC', '0'))\n"
            "st = os.environ.get('FAKE_STATE', 'done')\n"
            "open(os.path.join(w, 'SUMMARY.md'), 'w').write(open(os.environ['FAKE_SUMMARY']).read())\n"
            "json.dump({'broker_truth': {'status': st}, 'exit_order_driver': {'status': 'done'}},"
            " open(os.path.join(w, 'state.json'), 'w'))\n"
            "open(os.path.join(w, 'exit_order_driver', 'survivors.txt'), 'w').write(os.environ['FAKE_SURV'])\n"
            "open(os.path.join(w, 'exit_order_driver', 'mutmut.log'), 'w').write('line\\n' * 500)\n"
            "sys.exit(rc)\n")
sfile = os.path.join(TMP, "summary.md")
open(sfile, "w").write(SUMMARY)
os.environ.update(FAKE_SUMMARY=sfile, FAKE_SURV=surv([("x__tick__mutmut_1", 1, "a = 1", "a = 2")]))
rc1 = W.do_run(work, out, keep=2, runner=fake)
argv = json.load(open(os.path.join(TMP, "argv.json")))
first = os.path.realpath(os.path.join(out, "latest"))
res = json.load(open(os.path.join(first, "result.json")))
tail = open(os.path.join(first, "logs", "exit_order_driver.log.tail")).read().count("\n")
chk("TC-MUT-0019", "a run starts every module afresh (--fresh, the given --work) and keeps a dated snapshot: "
    "SUMMARY, state, survivors, log tails, result.json, report.md; latest points at it; exit 0",
    rc1 == 0 and argv == ["--fresh", "--work", work] and res["complete"] and res["runner_exit"] == 0
    and os.path.exists(os.path.join(first, "survivors", "exit_order_driver.txt"))
    and os.path.exists(os.path.join(first, "SUMMARY.md")) and tail == 200
    and "First run here" in open(os.path.join(first, "report.md")).read(), (rc1, argv, res.get("complete"), tail))
os.environ["FAKE_SURV"] = surv([("x__tick__mutmut_1", 1, "a = 1", "a = 2"), ("x__tick__mutmut_2", 2, "b = 1", "b = 9")])
W.do_run(work, out, keep=2, runner=fake)
second = os.path.realpath(os.path.join(out, "latest"))
rep2 = open(os.path.join(second, "report.md")).read()
chk("TC-MUT-0019", "the next run compares with the last one: the new survivor's diff is in the report",
    second != first and f"Compared with `{os.path.basename(first)}`" in rep2
    and "New survivors in exit_order_driver (1)" in rep2 and "+b = 9" in rep2, rep2[:800])
W.do_run(work, out, keep=2, runner=fake)
runs = sorted(d for d in os.listdir(out) if W.RUN_DIR.fullmatch(d))
chk("TC-MUT-0019", "only the newest --keep runs are kept", len(runs) == 2 and os.path.basename(first) not in runs, runs)
nd = W.new_run_dir(out, W.time.mktime(W.time.strptime(runs[-1][:15], "%Y-%m-%d_%H%M")))
chk("TC-MUT-0019", "a new run in the same minute sorts after every run kept, even after its first folder "
    "was pruned", os.path.basename(nd) > runs[-1], (nd, runs))
os.rmdir(nd)

# ── TC-MUT-0020 a run that did not finish ────────────────────────────
os.environ.update(FAKE_RC="1", FAKE_STATE="stopped")
rc3 = W.do_run(work, out, keep=5, runner=fake)
last = os.path.realpath(os.path.join(out, "latest"))
r3 = json.load(open(os.path.join(last, "result.json")))
head = open(os.path.join(last, "report.md")).read().splitlines()[2]
chk("TC-MUT-0020", "a module not done or a failed runner: exit 1, result not complete, report headed INCOMPLETE "
    "with the module and the runner's exit code", rc3 == 1 and not r3["complete"] and "INCOMPLETE" in head
    and "broker_truth stopped" in head and "runner exit 1" in head, (rc3, head))
os.environ.update(FAKE_RC="0", FAKE_STATE="done")
snap_out = os.path.join(TMP, "snap")
rc4 = W.do_run(work, snap_out, keep=5, runner="/nonexistent/runner.py", kind="snapshot")
r4 = json.load(open(os.path.join(os.path.realpath(os.path.join(snap_out, "latest")), "result.json")))
chk("TC-MUT-0020", "snapshot keeps what the work folder holds without running anything (the baseline)",
    rc4 == 0 and r4["kind"] == "snapshot" and r4["modules"]["exit_order_driver"]["status"] == "done", r4.get("kind"))

# ── TC-MUT-0021 the launchd job ──────────────────────────────────────
wd, hh, mm = W.parse_when(W.defaults()["--day"], W.defaults()["--time"])
pl = W.build_plist(wd, hh, mm, "/w", "/o", python="/py", path_env="/bin")
pa = pl["ProgramArguments"]
chk("TC-MUT-0021", "the default job is Saturday 10:00 local time (IST on the Macs), kept awake by caffeinate, "
    "at normal CPU priority (Nice 5, not Background), logging to <out>/launchd.log",
    pl["Label"] == "com.scalp.weekly-mutation" and pl["StartCalendarInterval"] == {"Weekday": 6, "Hour": 10, "Minute": 0}
    and pa[:3] == ["/usr/bin/caffeinate", "-i", "/py"] and pa[3].endswith("scripts/mutation/weekly.py")
    and pa[4:] == ["tick", "--notify", "--work", "/w", "--out", "/o", "--day", "sat", "--time", "10:00"]
    and pl["ProcessType"] == "Standard" and pl["Nice"] == 5 and pl["LowPriorityIO"] is True
    and pl["StandardOutPath"] == "/o/launchd.log", pl)
# ── WEEKLY_RESUME_20261220 ── (TD-307) the job also runs at login and every 30 min, to carry on
chk("TC-MUT-0021", "the job also starts at login (RunAtLoad) and every 30 minutes (StartInterval 1800), "
    "so a restarted or woken Mac carries on an unfinished run", pl["RunAtLoad"] is True
    and pl["StartInterval"] == 1800, pl)
agents_before = os.path.exists(W.AGENTS) and sorted(os.listdir(W.AGENTS))
r = subprocess.run([sys.executable, os.path.join(HERE, "weekly.py"), "install", "--print", "--day", "sun",
                    "--time", "09:30", "--out", os.path.join(TMP, "o2")], capture_output=True, env=dict(os.environ))
shown = plistlib.loads(r.stdout) if r.returncode == 0 else {}
chk("TC-MUT-0021", "install --print shows the plist for another day / time and changes nothing",
    shown.get("StartCalendarInterval") == {"Weekday": 0, "Hour": 9, "Minute": 30}
    and not os.path.exists(os.path.join(TMP, "o2"))
    and (os.path.exists(W.AGENTS) and sorted(os.listdir(W.AGENTS))) == agents_before, (r.returncode, r.stderr[-300:]))
bad = subprocess.run([sys.executable, os.path.join(HERE, "weekly.py"), "install", "--print", "--day", "xyz"],
                     capture_output=True, text=True)
chk("TC-MUT-0021", "a bad --day is refused (exit 2)", bad.returncode == 2 and "bad arguments" in bad.stderr, bad.stderr)

# ── WEEKLY_RESUME_20261220 ── (TD-307 / DEF-226) a run that survives a lid, a sleep, a restart
L = lambda y, mo, d, h, mi: W.time.mktime((y, mo, d, h, mi, 0, 0, 0, -1))   # noqa: E731  local time
SAT10 = L(2026, 12, 19, 10, 0)                                       # Saturday 19 Dec 2026 10:00
# ── TC-MUT-0023 the week's slot, market hours, the next open ─────────
chk("TC-MUT-0023", "the week's slot is the last Saturday 10:00 on or before now",
    W.slot_of(SAT10, 6, 10, 0) == SAT10 and W.slot_of(SAT10 - 60, 6, 10, 0) == L(2026, 12, 12, 10, 0)
    and W.slot_of(L(2026, 12, 20, 15, 0), 6, 10, 0) == SAT10 and W.slot_of(L(2026, 12, 25, 23, 0), 6, 10, 0) == SAT10
    and W.slot_of(L(2026, 12, 26, 10, 0), 6, 10, 0) == L(2026, 12, 26, 10, 0)
    and W.slot_of(L(2026, 12, 23, 12, 0), 0, 9, 30) == L(2026, 12, 20, 9, 30))
chk("TC-MUT-0023", "market hours are Mon–Fri 08:45 to 15:45 local time; weekends never",
    [W.in_market(L(2026, 12, 21, h, mi)) for h, mi in ((8, 44), (8, 45), (15, 44), (15, 45))]
    == [False, True, True, False] and not W.in_market(L(2026, 12, 19, 10, 0))
    and not W.in_market(L(2026, 12, 20, 12, 0)) and W.in_market(L(2026, 12, 25, 12, 0)))
chk("TC-MUT-0023", "the next open: Saturday → Monday 08:45; Monday 08:45 → Tuesday; Friday evening → Monday",
    W.next_open(SAT10) == L(2026, 12, 21, 8, 45) and W.next_open(L(2026, 12, 21, 8, 45)) == L(2026, 12, 22, 8, 45)
    and W.next_open(L(2026, 12, 25, 16, 0)) == L(2026, 12, 28, 8, 45)
    and W.next_open(L(2026, 12, 21, 8, 44)) == L(2026, 12, 21, 8, 45))

# ── TC-MUT-0024… tick with a fake runner ─────────────────────────────
MODS = ["broker_truth", "exit_order_driver"]
tw, to = os.path.join(TMP, "twork"), os.path.join(TMP, "tout")
fake2 = os.path.join(TMP, "fake_runner2.py")
with open(fake2, "w") as f:
    f.write("import json, os, sys\n"
            "a = sys.argv[1:]\n"
            "w = a[a.index('--work') + 1]\n"
            "mod = a[a.index('--work') - 1]\n"
            "cf = os.path.join(os.path.dirname(w), 'calls.json')\n"
            "calls = json.load(open(cf)) if os.path.exists(cf) else []\n"
            "n = sum(1 for c in calls if c[c.index('--work') - 1] == mod)\n"
            "calls.append(a)\n"
            "json.dump(calls, open(cf, 'w'))\n"
            "plan = json.loads(os.environ.get('FAKE_PLAN', '{}')).get(mod, ['done'])\n"
            "st = plan[min(n, len(plan) - 1)]\n"
            "sp = os.path.join(w, 'state.json')\n"
            "state = json.load(open(sp)) if os.path.exists(sp) else {}\n"
            "state[mod] = {'status': st}\n"
            "os.makedirs(os.path.join(w, mod), exist_ok=True)\n"
            "json.dump(state, open(sp, 'w'))\n"
            "open(os.path.join(w, 'SUMMARY.md'), 'w').write(open(os.environ['FAKE_SUMMARY']).read())\n"
            "sys.exit(0 if st == 'done' or st.startswith('paused') else 1)\n")


def reset_tick():
    for d in (tw, to):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    cf = os.path.join(TMP, "calls.json")
    if os.path.exists(cf):
        os.remove(cf)


def calls():
    cf = os.path.join(TMP, "calls.json")
    return json.load(open(cf)) if os.path.exists(cf) else []


def T(now, plan=None):
    os.environ["FAKE_PLAN"] = json.dumps(plan or {})
    return W.tick(tw, to, 12, 6, 10, 0, runner=fake2, modules=MODS, now_fn=lambda: now)


def pend():
    return W._jload(os.path.join(to, "pending.json"))


reset_tick()
rc = T(SAT10 + 300)
cs = calls()
res = json.load(open(os.path.join(os.path.realpath(os.path.join(to, "latest")), "result.json")))
budget = str(int((L(2026, 12, 21, 8, 45) - SAT10 - 300) / 60))
chk("TC-MUT-0024", "due on Saturday: every module runs on its own, afresh, with a budget up to Monday's open; "
    "then a snapshot (slot recorded), latest, the slot marked done and nothing left pending; exit 0",
    rc == 0 and cs == [["--fresh", m, "--work", tw, "--budget-min", budget] for m in MODS]
    and res["complete"] and res["slot"] == SAT10 and W.done_slot(to) == SAT10 and pend() is None, (rc, cs, res.get("slot")))
rc = T(SAT10 + 3600)
chk("TC-MUT-0024", "the same week again (the 30-minute tick): nothing runs", rc == 0 and len(calls()) == 2, calls())

reset_tick()
W._jsave(os.path.join(to, "pending.json"),
         {"slot": SAT10, "started": SAT10, "mods": {"broker_truth": {"status": "done", "tries": 1, "begun": True},
                                                     "exit_order_driver": {"status": "running", "tries": 1, "begun": True}}})
rc = T(L(2026, 12, 19, 18, 30))
cs = calls()
chk("TC-MUT-0025", "after a restart killed the run mid-module: the next tick carries on that module WITHOUT "
    "--fresh (mutmut resumes), skips the finished one and writes the snapshot",
    rc == 0 and len(cs) == 1 and cs[0][:2] == ["exit_order_driver", "--work"] and "--fresh" not in cs[0]
    and pend() is None and W.done_slot(to) == SAT10, cs)

reset_tick()
W.set_done_slot(to, L(2026, 12, 12, 10, 0))
rc = T(L(2026, 12, 21, 10, 0))
chk("TC-MUT-0026", "a run due on Monday 10:00 (Mac off all weekend) waits for the close: nothing starts in "
    "market hours", rc == 0 and calls() == [] and pend() is None)
rc = T(L(2026, 12, 21, 8, 40))
chk("TC-MUT-0026", "less than 10 minutes before the open: nothing starts", rc == 0 and calls() == [] and pend() is not None
    and all(v["tries"] == 0 for v in pend()["mods"].values()), pend())
rc = T(L(2026, 12, 21, 16, 0), {"broker_truth": ["paused (budget) — rerun to resume"]})
p = pend()
chk("TC-MUT-0026", "a module stopped by its budget at the open is paused, not failed: the run waits, pending",
    rc == 0 and p and p["mods"]["broker_truth"]["status"] == "paused (market hours)"
    and p["mods"]["broker_truth"]["tries"] == 0 and len(calls()) == 1
    and calls()[0][-1] == str(int((L(2026, 12, 22, 8, 45) - L(2026, 12, 21, 16, 0)) / 60)), (p, calls()))
rc = T(L(2026, 12, 22, 16, 0))
cs = calls()
chk("TC-MUT-0026", "after the close it carries on: the paused module resumes (no --fresh), the next starts afresh",
    rc == 0 and len(cs) == 3 and "--fresh" not in cs[1] and cs[1][0] == "broker_truth" and cs[2][0] == "--fresh"
    and pend() is None, cs)

reset_tick()
rc = T(SAT10 + 60, {"broker_truth": ["mutmut exit 2 (see log)"]})
res = json.load(open(os.path.join(os.path.realpath(os.path.join(to, "latest")), "result.json")))
nb = [c for c in calls() if "broker_truth" in c]
chk("TC-MUT-0027", "a module that keeps failing is tried 3 times (then resumed, never afresh again), given up, "
    "the others still run, and the run is kept as INCOMPLETE: exit 1",
    rc == 1 and len(nb) == 3 and "--fresh" in nb[0] and "--fresh" not in nb[1] + nb[2]
    and res["modules_run"]["broker_truth"]["status"] == "gave up"
    and res["modules_run"]["exit_order_driver"]["status"] == "done" and not res["complete"]
    and W.done_slot(to) == SAT10, (rc, nb, res.get("modules_run")))

reset_tick()
W._jsave(os.path.join(to, "pending.json"),
         {"slot": L(2026, 12, 12, 10, 0), "started": L(2026, 12, 12, 10, 0),
          "mods": {m: {"status": "running", "tries": 1, "begun": True} for m in MODS}})
rc = T(SAT10 + 60)
runs = sorted(d for d in os.listdir(to) if W.RUN_DIR.fullmatch(d))
first = json.load(open(os.path.join(to, runs[0], "result.json"))) if runs else {}
chk("TC-MUT-0028", "last week's run still unfinished when this week's is due: it is kept as INCOMPLETE "
    "(said why), then this week's run starts afresh",
    len(runs) == 2 and first.get("closed_because") == "next week's run due" and not first.get("complete")
    and first.get("slot") == L(2026, 12, 12, 10, 0) and W.done_slot(to) == SAT10
    and [c[0] for c in calls()] == ["--fresh", "--fresh"], (runs, first.get("closed_because"), calls()))

reset_tick()
import fcntl  # noqa: E402
held = open(os.path.join(to, "tick.lock"), "w")
fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
rc = T(SAT10 + 60)
held.close()
chk("TC-MUT-0029", "a tick while another is running does nothing", rc == 0 and calls() == [] and pend() is None)
W.set_done_slot(to, 0)
rc = T(SAT10 + 60)
chk("TC-MUT-0029", "the lock is the process's: once that process ends the next tick runs", rc == 0 and len(calls()) == 2)

# ── MUT_TMP_EXITS_20261228 ── (DEF-380) TC-MUT-0040, 0041
fake3 = os.path.join(TMP, "fake_runner3.py")
with open(fake3, "w") as f:
    f.write("import json, os, sys\n"
            "a = sys.argv[1:]\n"
            "w = a[a.index('--work') + 1]\n"
            "mod = a[a.index('--work') - 1]\n"
            "seen = {d: sorted(os.listdir(os.path.join(w, 'tmp', d))) for d in sorted(os.listdir(os.path.join(w, 'tmp')))}\n"
            "cf = os.path.join(os.path.dirname(w), 'calls3.json')\n"
            "calls = json.load(open(cf)) if os.path.exists(cf) else []\n"
            "calls.append([a, seen])\n"
            "json.dump(calls, open(cf, 'w'))\n"
            "if os.environ.get('FAKE_BUSY') == mod:\n    sys.exit(75)\n"
            "sp = os.path.join(w, 'state.json')\n"
            "state = json.load(open(sp)) if os.path.exists(sp) else {}\n"
            "state[mod] = {'status': 'done'}\n"
            "os.makedirs(os.path.join(w, mod), exist_ok=True)\n"
            "json.dump(state, open(sp, 'w'))\n"
            "open(os.path.join(w, 'SUMMARY.md'), 'w').write(open(os.environ['FAKE_SUMMARY']).read())\n")


def T3(now):
    return W.tick(tw, to, 12, 6, 10, 0, runner=fake3, modules=MODS, now_fn=lambda: now)


def calls3():
    cf = os.path.join(TMP, "calls3.json")
    return json.load(open(cf)) if os.path.exists(cf) else []


reset_tick()
for d in ("broker_truth", "exit_order_driver", "_shared"):
    os.makedirs(os.path.join(tw, "tmp", d, "vet_mp_bt_left", "deep"))
    open(os.path.join(tw, "tmp", d, "left_file"), "w").close()
os.makedirs(os.path.join(tw, "tmp", "kill_switch", "in_use"))
held = os.open(os.path.join(tw, "tmp", "kill_switch"), os.O_RDONLY)     # a run by hand is on this module
fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
rc = T3(SAT10 + 300)
c3 = calls3()
chk("TC-MUT-0040", "the weekly job first empties the temp folders a killed run left (10 GB on 27 Dec): the first module "
    "already finds its own and the other module's folder empty. A folder that a run going by hand holds is not "
    "touched, nor the shared one while that run goes",
    rc == 0 and len(c3) == 2 and c3[0][1] == {"_shared": ["left_file", "vet_mp_bt_left"], "broker_truth": [],
                                               "exit_order_driver": [], "kill_switch": ["in_use"]}, (rc, c3))
os.close(held)
reset_tick()
if os.path.exists(os.path.join(TMP, "calls3.json")):
    os.remove(os.path.join(TMP, "calls3.json"))
os.makedirs(os.path.join(tw, "tmp"))
os.environ["FAKE_BUSY"] = "broker_truth"
rc = T3(SAT10 + 300)
p1, n1 = pend(), len(calls3())
runs1 = [d for d in os.listdir(to) if W.RUN_DIR.fullmatch(d)]
del os.environ["FAKE_BUSY"]
rc2 = T3(SAT10 + 2100)
c3 = calls3()
chk("TC-MUT-0041", "another run is on the module the weekly job wants (the runner says so, exit 75): the job waits, "
    "nothing counts as a failed go and no report is written; the next tick starts the module afresh and finishes "
    "the week",
    rc == 0 and n1 == 1 and runs1 == [] and p1 and p1["mods"]["broker_truth"]["tries"] == 0
    and p1["mods"]["broker_truth"]["begun"] is False and p1["mods"]["broker_truth"]["status"].startswith("waiting")
    and rc2 == 0 and len(c3) == 3 and c3[1][0][0] == "--fresh" and pend() is None and W.done_slot(to) == SAT10,
    (rc, n1, runs1, p1, rc2, [c[0] for c in c3]))

# ── TC-MUT-0022 standard library only ────────────────────────────────
tree = ast.parse(open(os.path.join(HERE, "weekly.py"), encoding="utf-8").read())
mods = {(n.module if isinstance(n, ast.ImportFrom) else a.name).split(".")[0]
        for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
        for a in (n.names if isinstance(n, ast.Import) else [n])}
nonstd = sorted(m for m in mods if m not in sys.stdlib_module_names)
chk("TC-MUT-0022", "weekly.py imports the standard library only (it runs on the system python3)", not nonstd, nonstd)

shutil.rmtree(TMP, ignore_errors=True)
print("\nALL WEEKLY MUTATION CHECKS PASSED" if not F else f"\n{F} check(s) FAILED")
sys.exit(1 if F else 0)
