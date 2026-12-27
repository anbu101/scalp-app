#!/usr/bin/env python3
# =====================================================================
#  apply_mut_alert_words.py  —  fence MUT_ALERT_WORDS_20261227
#  (on top of WEEKLY_RESUME_20261220 and PAUSE_EXITS_20261224; TD-372 / DEF-326, TD-373 / DEF-327)
#
#  26 Dec 2026, weekly mutation run: broker_truth and kill_switch were not scored. The suite
#  app/event_bus/test_alert_words.py (25 Dec) reads the app's source; in mutmut's copy a module's
#  file holds every mutant at once, so it found made-up alert codes ("XXKILL_SWITCHXX") and failed
#  before any mutant was tried. The app is not at fault. The run also showed two small test gaps.
#  Changes (tests and tooling only, no app code):
#    scripts/mutation/mutmut_run.py                 test_alert_words.py is never offered to mutmut
#    scripts/mutation/test_mutmut_run.py            TC-MUT-0030
#    backend/app/execution/test_order_once.py       TC-PAUSE-0042: the second of two equal GTTs is at
#                                                   the broker, its answer lost: found, not sent again
#    backend/app/execution/test_execution_router_forwarding.py   TC-EXEC-0296 also covers
#                                                   get_positions_raw_or_none (broker without the read)
#  The desktop/src-tauri/backend build copies of the two backend tests are written too, when they exist.
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_mut_alert_words.py
#  Undo:                  python3 apply_mut_alert_words.py --rollback
# =====================================================================
import os, shutil, subprocess, sys, tempfile

FENCE = "MUT_ALERT_WORDS_20261227"
PARENTS = [("scripts/mutation/weekly.py", "WEEKLY_RESUME_20261220"),
           ("backend/app/execution/test_order_once.py", "PAUSE_EXITS_20261224")]
BAK = ".bak-" + FENCE

RUN = "scripts/mutation/mutmut_run.py"
RUN_OLD = '''    "app/dev/test_paper_eod.py": "runs against the Mac's app.db",
}
'''
RUN_NEW = f'''    "app/dev/test_paper_eod.py": "runs against the Mac's app.db",
    # ── {FENCE} ── (DEF-326) it failed before the first mutant: two modules went unscored
    "app/event_bus/test_alert_words.py": "reads the alert texts in the source; mutmut's copy of a module holds "
                                         "every mutant at once, so it finds made-up ones",
}}
'''
TR = "scripts/mutation/test_mutmut_run.py"
TR_OLD = "# 0002 work-folder guard\n"
TR_NEW = f'''# ── {FENCE} ── (DEF-326)
AW = "app/event_bus/test_alert_words.py"
chk("TC-MUT-0030", "the suite that reads every alert in the source is there, and is offered to no module",
    os.path.exists(os.path.join(R.BACKEND, AW)) and AW in bad and all(AW not in v for v in offered.values()),
    [m for m, v in offered.items() if AW in v])

''' + TR_OLD
OO = "backend/app/execution/test_order_once.py"
OO_OLD = '''          "first slice's GTT is left armed, not cancelled as a late double", not bad, "; ".join(bad))
'''
OO_NEW = OO_OLD + f'''    # ── {FENCE} ── (DEF-327) the lookup must go on past the first slice's GTT
    bad = []
    for name, place in (("two-sided", oco), ("stop only", stop)):
        ex = setup(("A", "B"))
        first, _ = place(ex)
        MODE["http://A"] = "timeout_after_send"            # the second slice's GTT is there, its answer is lost
        second, err = place(ex)
        ids = [str(g["id"]) for g in K.get_gtts()]
        if not (len(ids) == 2 and ids[0] == str(first) and ids[1] == str(second) and not PAGES):
            bad.append(f"{{name}}: first={{first}} second={{second}} armed={{ids}} pages={{len(PAGES)}} err={{err!r}}")
    check("TC-PAUSE-0042 second of two equal slices is at the broker, only its answer is lost: it is found behind the "
          "first one and NOT sent again (two GTTs armed, not three)", not bad, "; ".join(bad))
'''
RF = "backend/app/execution/test_execution_router_forwarding.py"
RF_OLD = '''                                       ("get_gtt_status", ("901",)), ("get_open_positions_or_none", ()),
                                       ("modify_order", ("O1", 12.5)), ("fresh_sell_entry_limit", (S,)),
'''
RF_NEW = f'''                                       ("get_gtt_status", ("901",)), ("get_open_positions_or_none", ()),
                                       ("get_positions_raw_or_none", ()),      # ── {FENCE} ── (TD-373)
                                       ("modify_order", ("O1", 12.5)), ("fresh_sell_entry_limit", (S,)),
'''
EDITS = [(RUN, [(RUN_OLD, RUN_NEW)]), (TR, [(TR_OLD, TR_NEW)]), (OO, [(OO_OLD, OO_NEW)]), (RF, [(RF_OLD, RF_NEW)])]
SUITES = [TR, OO, RF]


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


ALL = [r for r, _e in EDITS] + ["desktop/src-tauri/" + r for r in (OO, RF)]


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

home = tempfile.mkdtemp(prefix="apply_mut_alert_words_home_")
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
