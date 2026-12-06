#!/usr/bin/env python3
# =====================================================================
#  apply_track_bt_tools.py  —  fence TRACK_BT_TOOLS_20261206
#  (parents: .gitignore PRECOMMIT_20261117 · checklist GATE_FIXTURE_EXEMPT_20261128 / TEST_HOME_GUARD_20261127)
#
#  DEF-135 / TD-161. The .gitignore rule `tools/` (meant for the root tools/ folder: license
#  keys, lab) matched EVERY tools/ folder, so backend/app/backtest/tools/ — the corpus
#  sanitizer and the expiry-era relabel CLI — was never in git. CI builds every release from
#  git, so since 2 Aug 2026 (504b1d12) each CI release has shipped WITHOUT the sanitizer:
#  candle_source.py's fail-open import fails and backtests run on an unchecked corpus.
#
#   .gitignore                           `tools/` -> `/tools/` + `backend/app/tools/` (as before);
#                                        backend/app/backtest/tools/ is no longer ignored
#   backend/app/backtest/tools/*.py      git add (unchanged content; desktop copy synced)
#   backend/app/tools/corpus_sanitizer.py  deleted (+ desktop copy): an untracked, unimported
#                                        duplicate of the backtest copy (differs only in the final newline)
#   scripts/check_import_targets.py      NEW gate: every app.* module imported by tracked backend
#                                        code is in git (lazy imports included)
#   scripts/test_check_import_targets.py NEW TC-IMPORT-0001…0006
#   .github/workflows/build-release.yml  the gate runs in all 3 builds before PyInstaller; the
#                                        3 required-module lists name app.backtest.tools.corpus_sanitizer
#   desktop/build-scalp.sh               local build runs the gate (loud warning; CI is the hard fail)
#   scripts/checklist/items.py           CL-23: an added app.* import whose module is on disk but not in git
#   scripts/test_reliability_checklist.py TC-GATE-0082…0085; 0038/0040 count 23 items
#   REPO_MAP.md, scripts/regression/MASTER_SUITE.md  refreshed
#
#  Run ONLY this script:   cd ~/dev/scalp-app && python3 apply_track_bt_tools.py
#  Options: --repo PATH  --rollback
# =====================================================================
import os, shutil, subprocess, sys, tempfile

FENCE = "TRACK_BT_TOOLS_20261206"
GI, ITEMS, TGATE = ".gitignore", "scripts/checklist/items.py", "scripts/test_reliability_checklist.py"
WF, BUILD = ".github/workflows/build-release.yml", "desktop/build-scalp.sh"
GATE, TIMP = "scripts/check_import_targets.py", "scripts/test_check_import_targets.py"
BT_TOOLS = ["backend/app/backtest/tools/__init__.py", "backend/app/backtest/tools/corpus_sanitizer.py",
            "backend/app/backtest/tools/relabel_expiry_era.py"]
OLD_SAN = ["backend/app/tools/corpus_sanitizer.py", "desktop/src-tauri/backend/app/tools/corpus_sanitizer.py"]
DESK = "desktop/src-tauri/"
GENERATED = ["REPO_MAP.md", "scripts/regression/MASTER_SUITE.md"]
EDITED = [GI, ITEMS, TGATE, WF, BUILD]

GATE_SRC = '#!/usr/bin/env python3\n# scripts/check_import_targets.py — ── TRACK_BT_TOOLS_20261206 ── (DEF-135, TD-161)\n#\n# Every `app.*` module that git-tracked backend code imports must itself be in git.\n#\n# Why: CI (GitHub Actions) builds every release from a git checkout. A module that is\n# on disk but not in git — untracked, or caught by a .gitignore rule — works on the\n# Mac that has it and is simply ABSENT from the release. From 2 Aug 2026 (504b1d12)\n# to v12.0.46, a `.gitignore` rule `tools/` kept backend/app/backtest/tools/ out of\n# git, so candle_source.py\'s (fail-open) import of the corpus sanitizer failed in\n# every CI build and backtests ran on an unchecked corpus.\n#\n# Lazy imports inside functions and try blocks count: they are the ones that fail\n# quietly. Relative imports are not used under backend/app and are not checked.\n#\n#   python3 scripts/check_import_targets.py            exit 1 and a list when a target is not in git\n#   python3 scripts/check_import_targets.py --repo P\n# Run by CI before PyInstaller (all three builds) and by desktop/build-scalp.sh.\n# Stdlib only.\nimport ast\nimport os\nimport subprocess\nimport sys\n\n# Imports in old code that point at modules which have never existed in the repo\n# (dead code, not a packaging gap). A NEW entry here needs a reason.\nKNOWN_MISSING = {\n    ("backend/app/main.py", "app.trading.slot_executor"),             # legacy entry point; api_server.py is the app\n    ("backend/app/marketdata/ltp_provider.py", "app.marketdata.option_tick_state"),  # guarded, module never existed\n    ("backend/app/tests/dry_run_dual_option.py", "app.engine.candle_engine"),        # old manual dry run\n    ("backend/app/tools/manual_sim_test.py", "app.sim.sim_price_provider"),          # old manual sim script\n    ("backend/app/tools/manual_sim_test.py", "app.sim.sim_mode"),\n}\n\n\ndef tracked_files(repo):\n    r = subprocess.run(["git", "-c", "core.quotepath=false", "ls-files", "-z", "backend/app"], cwd=repo,\n                       capture_output=True, text=True, encoding="utf-8", errors="replace")\n    if r.returncode:\n        sys.exit(f"check_import_targets: git ls-files failed: {r.stderr.strip()}")\n    return {p for p in r.stdout.split("\\0") if p}\n\n\ndef app_imports(src):\n    """(line, module, name-or-None) for every absolute `app.*` import, at any depth."""\n    try:\n        tree = ast.parse(src)\n    except SyntaxError:\n        return\n    for n in ast.walk(tree):\n        if isinstance(n, ast.Import):\n            for a in n.names:\n                if a.name == "app" or a.name.startswith("app."):\n                    yield n.lineno, a.name, None\n        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module and \\\n                (n.module == "app" or n.module.startswith("app.")):\n            for a in n.names:\n                yield n.lineno, n.module, a.name\n\n\ndef module_files(mod):\n    base = "backend/" + mod.replace(".", "/")\n    return (base + ".py", base + "/__init__.py")\n\n\ndef problems(repo):\n    tracked = tracked_files(repo)\n    out = []\n    for p in sorted(tracked):\n        if not p.endswith(".py"):\n            continue\n        try:\n            src = open(os.path.join(repo, p), encoding="utf-8", errors="replace").read()\n        except OSError:\n            continue\n        for line, mod, name in app_imports(src):\n            cands = [mod] + ([f"{mod}.{name}"] if name and name != "*" else [])\n            for i, m in enumerate(cands):\n                files = module_files(m)\n                if any(f in tracked for f in files):\n                    continue\n                on_disk = [f for f in files if os.path.exists(os.path.join(repo, f))]\n                if i == 1 and not on_disk:\n                    continue            # `from app.x import name`: name is an attribute, not a module\n                if not on_disk and (p, m) in KNOWN_MISSING:\n                    continue\n                why = (f"{on_disk[0]} is on disk but NOT in git (untracked or .gitignored) — "\n                       f"CI builds from git and ships without it" if on_disk\n                       else "no such module in git — a CI build cannot import it")\n                out.append(f"{p}:{line}: imports {m}: {why}")\n    return out\n\n\ndef main(argv):\n    repo = os.path.abspath(argv[argv.index("--repo") + 1]) if "--repo" in argv else os.getcwd()\n    bad = problems(repo)\n    if bad:\n        print("IMPORT TARGETS NOT IN GIT — a release built from git would lack these modules:")\n        for b in bad:\n            print("  " + b)\n        print("Fix: git add the module (narrow the .gitignore rule that hides it), or remove the import.")\n        return 1\n    print("import targets: every app.* module imported by tracked backend code is in git")\n    return 0\n\n\nif __name__ == "__main__":\n    sys.exit(main(sys.argv[1:]))\n'
TIMP_SRC = '#!/usr/bin/env python3\n# scripts/test_check_import_targets.py — ── TRACK_BT_TOOLS_20261206 ── (DEF-135, TD-161) TC-IMPORT-0001…0006\n#\n# Checks of scripts/check_import_targets.py (the CI / build gate: every app.* module that\n# tracked backend code imports is itself in git) in throw-away git repos — never this repo.\n#   python3 scripts/test_check_import_targets.py      (stdlib; exit 1 on a failure)\nimport os\nimport shutil\nimport subprocess\nimport sys\nimport tempfile\n\nROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\nGATE = os.path.join(ROOT, "scripts", "check_import_targets.py")\nENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",\n           GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")\nENV["HOME"] = tempfile.mkdtemp(prefix="impgate_home_")\nF = 0\n\n\ndef chk(tc, msg, ok, info=""):\n    global F\n    print(("  ok   " if ok else "  FAIL ") + f"{tc} {msg}" + ("" if ok else f"  -> {str(info)[:600]}"))\n    F += 0 if ok else 1\n\n\ndef git(d, *a):\n    return subprocess.run(["git", *a], cwd=d, env=ENV, capture_output=True, text=True)\n\n\ndef put(d, rel, text):\n    p = os.path.join(d, rel)\n    os.makedirs(os.path.dirname(p), exist_ok=True)\n    with open(p, "w", encoding="utf-8") as f:\n        f.write(text)\n\n\ndef run(d):\n    r = subprocess.run([sys.executable, GATE, "--repo", d], env=ENV, capture_output=True, text=True)\n    return r.returncode, r.stdout + r.stderr\n\n\nLAZY = ("def load():\\n    try:\\n        from app.bt.tools.san import ensure\\n    except Exception:\\n"\n        "        ensure = None\\n    return ensure\\n")\n\nd = tempfile.mkdtemp(prefix="impgate_")\ngit(d, "init", "-q", "-b", "main")\nput(d, ".gitignore", "tools/\\n")\nfor rel in ("backend/app/__init__.py", "backend/app/bt/__init__.py", "backend/app/bt/data/__init__.py",\n            "backend/app/bt/tools/__init__.py"):\n    put(d, rel, "")\nput(d, "backend/app/bt/tools/san.py", "def ensure():\\n    return 1\\n")\nput(d, "backend/app/bt/data/src.py", LAZY)\ngit(d, "add", "-A")\ngit(d, "commit", "-qm", "base")\n\nrc, out = run(d)\nchk("TC-IMPORT-0001", "a lazy import (in a function, in try) of a module that .gitignore keeps out of git fails, "\n    "naming the file and that it is on disk but not in git",\n    rc == 1 and "backend/app/bt/data/src.py:3" in out and "backend/app/bt/tools/san.py is on disk but NOT in git" in out,\n    out)\n\ngit(d, "add", "-f", "backend/app/bt/tools")\ngit(d, "commit", "-qm", "track tools")\nrc, out = run(d)\nchk("TC-IMPORT-0002", "once the module is tracked, the gate passes", rc == 0 and "is in git" in out, out)\n\nput(d, "backend/app/bt/data/attr.py", "from app.bt.tools.san import ensure\\nfrom app.bt import tools\\n")\ngit(d, "add", "-A")\ngit(d, "commit", "-qm", "attr")\nrc, out = run(d)\nchk("TC-IMPORT-0003", "`from app.x import name` where name is a function or a tracked subpackage is no finding",\n    rc == 0, out)\n\nshutil.rmtree(os.path.join(d, "backend/app/bt/tools"))\ngit(d, "rm", "-rq", "--cached", "backend/app/bt/tools")\ngit(d, "commit", "-qm", "drop tools")\nrc, out = run(d)\nchk("TC-IMPORT-0004", "a module in no checkout at all (as on CI when it was never committed) fails: \'no such module in git\'",\n    rc == 1 and "imports app.bt.tools.san: no such module in git" in out, out)\n\ngit(d, "rm", "-q", "backend/app/bt/data/src.py", "backend/app/bt/data/attr.py")\nput(d, "backend/app/main.py", "from app.trading.slot_executor import SlotExecutor\\n")\ngit(d, "add", "-A")\ngit(d, "commit", "-qm", "legacy")\nrc, out = run(d)\nchk("TC-IMPORT-0005", "a legacy import on the known-missing baseline (main.py -> app.trading.slot_executor) is no finding",\n    rc == 0, out)\nput(d, "backend/app/bt/data/new.py", "from app.trading.slot_executor import SlotExecutor\\n")\ngit(d, "add", "-A")\ngit(d, "commit", "-qm", "new")\nrc, out = run(d)\nchk("TC-IMPORT-0006", "…but the same missing module imported from any other file fails",\n    rc == 1 and "backend/app/bt/data/new.py:1: imports app.trading.slot_executor" in out\n    and "backend/app/main.py" not in out, out)\n\nshutil.rmtree(d, ignore_errors=True)\nshutil.rmtree(ENV["HOME"], ignore_errors=True)\nprint("\\n" + ("ALL IMPORT-TARGET GATE CHECKS PASSED" if F == 0 else f"{F} FAILURES"))\nsys.exit(1 if F else 0)\n'
CL23_SRC = '\n# ── CL-23 an imported app.* module is in git ── TRACK_BT_TOOLS_20261206 ── (DEF-135)\nAPP_IMPORT = re.compile(r"^\\s*(?:from\\s+(app(?:\\.\\w+)*)\\s+import\\s+(.+)|import\\s+(app(?:\\.\\w+)*))")\n\n\ndef _git_tracked(path):\n    import subprocess\n    r = subprocess.run(["git", "ls-files", "--error-unmatch", "--", path], capture_output=True, text=True)\n    return r.returncode == 0\n\n\ndef cl23(ctx):\n    import os\n    hits = added(ctx, lambda p: p.startswith("backend/app/") and p.endswith(".py"), APP_IMPORT)\n    if not hits:\n        return False, [], ""\n    in_change = {f.path for f in ctx.files if f.status != "D"}\n    out, seen = [], set()\n    for p, n, s in hits:\n        m = APP_IMPORT.match(s)\n        mod = m.group(1) or m.group(3)\n        mods = [mod]\n        if m.group(1):\n            names = m.group(2).strip().strip("()").split(",")\n            mods += [mod + "." + x.split(" as ")[0].strip() for x in names if re.fullmatch(r"\\w+", x.split(" as ")[0].strip())]\n        for md in mods:\n            base = "backend/" + md.replace(".", "/")\n            for f in (base + ".py", base + "/__init__.py"):\n                if (p, f) in seen or not os.path.isfile(f):\n                    continue\n                seen.add((p, f))\n                if f in in_change or _git_tracked(f):\n                    continue\n                out.append(f"{p}:{n}: imports {md}, but {f} is on disk and NOT in git (untracked or .gitignored) — "\n                           f"it works here and is missing from every CI release, which builds from git (DEF-135). "\n                           f"git add it (narrow the ignore rule: `git check-ignore -v {f}`).")\n    return True, out, f"{len(hits)} app.* import line(s) checked"\n'

# ── .gitignore ──
GI_OLD = "\ntools/\n"
GI_NEW = ("\n# ── TRACK_BT_TOOLS_20261206 ── (DEF-135) was `tools/`, which matched EVERY tools/ folder and kept\n"
          "# backend/app/backtest/tools/ (the corpus sanitizer) out of git, so CI releases shipped without it.\n"
          "/tools/\n"
          "backend/app/tools/\n")

# ── items.py ──
IT_HDR_OLD = "── TEST_HOME_GUARD_20261127 ── CL-22 (DEF-113)\n"
IT_HDR_NEW = IT_HDR_OLD + "#                              ── TRACK_BT_TOOLS_20261206 ── CL-23 (DEF-135)\n"
IT_ITEMS_OLD = "\nITEMS = ["
IT_END_OLD = "and the next Kite login failed)\"),\n]"
IT_END_NEW = ("and the next Kite login failed)\"),\n"
              "    dict(id=\"CL-23\", kind=\"auto\", title=\"An imported app.* module is in git\", fn=cl23,\n"
              "         trigger=\"an added `import app.…` / `from app.… import` line in backend/app (lazy ones too)\",\n"
              "         check=\"the module's file is tracked, or added in the same commit — not only on this disk \"\n"
              "               \"(untracked, or caught by a .gitignore rule): CI builds every release from git\",\n"
              "         incidents=\"DEF-135 (6 Dec: `tools/` in .gitignore kept backend/app/backtest/tools/ out of git \"\n"
              "                   \"from 2 Aug; every CI release lacked the corpus sanitizer), f71ddf50 (29 Jun: \"\n"
              "                   \"candle_source.py itself had never been committed)\"),\n"
              "]")

# ── test_reliability_checklist.py ──
TG_HDR_OLD = "TC-GATE-0077…0079 (CL-22); 0038/0040 count 22 items\n"
TG_HDR_NEW = (TG_HDR_OLD + "#                                     ── TRACK_BT_TOOLS_20261206 ── (DEF-135) "
              "TC-GATE-0082…0085 (CL-23); 0038/0040 count 23 items\n")
TG_SUBS = [('"--list shows 22 items, each with trigger, check and incidents"',
            '"--list shows 23 items, each with trigger, check and incidents"'),
           ('"22 items" in out and out.count("incidents:") == 22 and out.count("trigger:") == 22',
            '"23 items" in out and out.count("incidents:") == 23 and out.count("trigger:") == 23'),
           ("unique ids CL-01…CL-22", "unique ids CL-01…CL-23"),
           ("range(1, 23)", "range(1, 24)")]
TG_ANCHOR = "\n# ── items.py itself ──"
TG_TESTS = '''
# ── TRACK_BT_TOOLS_20261206 ── CL-23: an imported app.* module is in git (DEF-135) ──
d = repo()
put(d, ".gitignore", "tools/\\n")
put(d, "backend/app/bt/tools/__init__.py", "")
put(d, "backend/app/bt/tools/san.py", "def ensure():\\n    return 1\\n")
git(d, "add", "-A")
git(d, "commit", "-qm", "ignored tools")
rc, out, fin = one(d, "backend/app/bt/data/src.py",
                   "def load():\\n    try:\\n        from app.bt.tools.san import ensure\\n    except Exception:\\n"
                   "        ensure = None\\n    return ensure\\n")
chk("TC-GATE-0082", "CL-23: a lazy import of a module that .gitignore keeps out of git fails (DEF-135)",
    status_of(fin, "CL-23") == "fail" and "backend/app/bt/tools/san.py is on disk and NOT in git" in out, (fin, out[-400:]))
git(d, "add", "-f", "backend/app/bt/tools")
git(d, "commit", "-qm", "track tools")
rc, out, fin = one(d, "backend/app/bt/data/src2.py", "from app.bt.tools import san\\n")
chk("TC-GATE-0083", "CL-23: once the module is tracked the same kind of import passes", status_of(fin, "CL-23") == "pass", fin)
put(d, "backend/app/bt/newmod.py", "X = 1\\n")
rc, out, fin = one(d, "backend/app/bt/data/src3.py", "import app.bt.newmod\\n")
chk("TC-GATE-0084", "CL-23: a new module committed together with its first import passes", status_of(fin, "CL-23") == "pass", fin)
rc, out, fin = one(d, "scripts/tool_x.py", "from app.bt.tools.san import ensure\\n")
chk("TC-GATE-0085", "CL-23: an app.* import outside backend/app does not trigger it", status_of(fin, "CL-23") is None, fin)
shutil.rmtree(d, ignore_errors=True)
'''

# ── build-release.yml ──
WF_PY = "      - name: Setup Python\n        uses: actions/setup-python@v5\n        with:\n          python-version: '3.10'\n"
WF_STEP = ("\n      # ── TRACK_BT_TOOLS_20261206 ── (DEF-135) a module only on a dev disk is absent from this build\n"
           "      - name: Import targets are in git — HARD FAIL\n"
           "        shell: bash\n"
           "        run: python scripts/check_import_targets.py\n")
WF_REQ = "            app.backtest.data.candle_source\n"
WF_REQ_NEW = WF_REQ + "            app.backtest.tools.corpus_sanitizer\n"

# ── build-scalp.sh ──
BS_OLD = ('      git ls-files --error-unmatch "$d/__init__.py" >/dev/null 2>&1 || echo "  WARN untracked: $d/__init__.py"\n'
          '    fi\n  done )\n')
BS_NEW = BS_OLD + (
    '# ── TRACK_BT_TOOLS_20261206 ── (DEF-135) every app.* module that tracked code imports must be in git:\n'
    '# CI builds releases from git, so a module only on this disk is missing from the release.\n'
    'if ! python3 "$PROJECT_ROOT/scripts/check_import_targets.py" --repo "$PROJECT_ROOT"; then\n'
    '  warn "IMPORT TARGETS NOT IN GIT (listed above): this local build has them, a CI release would NOT. Commit them before releasing."\n'
    'fi\n')


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isfile(os.path.join(repo, ITEMS)):
    alt = os.path.expanduser("~/dev/scalp-app")
    if os.path.isfile(os.path.join(alt, ITEMS)):
        repo = alt
    else:
        die(f"{repo} is not the scalp-app repo (no {ITEMS})")
say(f"repo: {repo}\nfence: {FENCE}")
P = lambda rel: os.path.join(repo, rel)
gitc = lambda *a: subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True)
desk_exists = os.path.isdir(P(DESK + "backend/app"))


def read(rel):
    return open(P(rel), encoding="utf-8").read()


def write(rel, text):
    os.makedirs(os.path.dirname(P(rel)) or repo, exist_ok=True)
    with open(P(rel), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


if "--rollback" in args:
    n = 0
    for rel in EDITED + GENERATED + OLD_SAN:
        b = P(rel) + ".bak-" + FENCE
        if os.path.exists(b):
            shutil.copy2(b, P(rel)); os.remove(b); n += 1
    for rel in (GATE, TIMP):
        if os.path.exists(P(rel)) and FENCE in read(rel):
            gitc("rm", "-q", "--cached", "--ignore-unmatch", rel)
            os.remove(P(rel)); n += 1
    gitc("rm", "-q", "--cached", "--ignore-unmatch", *BT_TOOLS)
    say(f"rolled back {n} file(s); {', '.join(BT_TOOLS)} unstaged (still on disk, ignored again)")
    sys.exit(0)

items = read(ITEMS)
if FENCE in items:
    say("✓ already applied — nothing to do")
    sys.exit(0)

# ── preconditions: clean targets, parent fences, anchors ──
st = gitc("status", "--porcelain", "--", *EDITED, *GENERATED).stdout.strip()
if st:
    die(f"uncommitted changes in the files this script edits — commit or discard them first:\n{st}")
gi, tg, wf, bs = read(GI), read(TGATE), read(WF), read(BUILD)
if "PRECOMMIT_20261117" not in gi:
    die(f"{GI} lacks the parent fence PRECOMMIT_20261117")
if "GATE_FIXTURE_EXEMPT_20261128" not in items or "TEST_HOME_GUARD_20261127" not in items:
    die(f"{ITEMS} lacks the parent fences GATE_FIXTURE_EXEMPT_20261128 / TEST_HOME_GUARD_20261127")
if "CL-23" in items:
    die(f"{ITEMS} already has a CL-23 (another change took the number) — re-plan this item")
for s, old, n, name in ((gi, GI_OLD, 1, ".gitignore `tools/` line"),
                        (items, IT_HDR_OLD, 1, "items.py header"), (items, IT_ITEMS_OLD, 1, "items.py ITEMS ="),
                        (items, IT_END_OLD, 1, "items.py end of ITEMS (CL-22 last)"),
                        (tg, TG_HDR_OLD, 1, "test header"), (tg, TG_ANCHOR, 1, "test items.py section"),
                        (wf, WF_PY, 3, "workflow Setup Python steps"), (wf, WF_REQ, 3, "workflow required-module lists"),
                        (bs, BS_OLD, 1, "build-scalp.sh untracked-marker check")) + tuple(
                        (tg, a, 1, "test count " + a[:30]) for a, _ in TG_SUBS):
    if s.count(old) != n:
        die(f"{name}: found {s.count(old)}x, expected {n} (changed since the parent fence?)")
for rel in BT_TOOLS:
    if not os.path.isfile(P(rel)):
        die(f"{rel} is not on disk — nothing to track (this script only fixes the ignore rule)")
for rel in (GATE, TIMP):
    if os.path.exists(P(rel)):
        die(f"{rel} already exists and is not this script's")
a, b = P(OLD_SAN[0]), P(BT_TOOLS[1])
if os.path.exists(a) and open(a, encoding="utf-8").read().rstrip("\n") != open(b, encoding="utf-8").read().rstrip("\n"):
    die(f"{OLD_SAN[0]} differs from {BT_TOOLS[1]} beyond the final newline — compare them by hand first")

# ── build the new texts (and check they compile) before touching anything ──
gi2 = gi.replace(GI_OLD, GI_NEW, 1)
items2 = (items.replace(IT_HDR_OLD, IT_HDR_NEW, 1).replace(IT_ITEMS_OLD, CL23_SRC + IT_ITEMS_OLD, 1)
          .replace(IT_END_OLD, IT_END_NEW, 1))
tg2 = tg.replace(TG_HDR_OLD, TG_HDR_NEW, 1).replace(TG_ANCHOR, TG_TESTS + TG_ANCHOR, 1)
for o, nw in TG_SUBS:
    tg2 = tg2.replace(o, nw, 1)
wf2 = wf.replace(WF_PY, WF_PY + WF_STEP).replace(WF_REQ, WF_REQ_NEW)
bs2 = bs.replace(BS_OLD, BS_NEW, 1)
for t, n in ((items2, ITEMS), (tg2, TGATE), (GATE_SRC, GATE), (TIMP_SRC, TIMP)):
    compile(t, n, "exec")

# ── write ──
for rel in EDITED + [r for r in OLD_SAN if os.path.exists(P(r))]:
    shutil.copy2(P(rel), P(rel) + ".bak-" + FENCE)
write(GI, gi2); write(ITEMS, items2); write(TGATE, tg2); write(WF, wf2); write(BUILD, bs2)
write(GATE, GATE_SRC); write(TIMP, TIMP_SRC)
os.chmod(P(GATE), 0o755); os.chmod(P(TIMP), 0o755)
for rel in OLD_SAN:
    if os.path.exists(P(rel)):
        os.remove(P(rel)); say(f"  deleted {rel} (backup .bak-{FENCE})")
if desk_exists:                                     # dual tree: the build copy matches backend/
    for rel in BT_TOOLS:
        if not os.path.exists(P(DESK + rel)) or open(P(DESK + rel), "rb").read() != open(P(rel), "rb").read():
            os.makedirs(os.path.dirname(P(DESK + rel)), exist_ok=True)
            shutil.copy2(P(rel), P(DESK + rel)); say(f"  synced {DESK + rel}")
ig = gitc("check-ignore", "-v", *BT_TOOLS).stdout.strip()
if ig:
    say(f"  ✗ still ignored after the .gitignore change:\n{ig}\n  run --rollback"); sys.exit(1)
r = gitc("add", "--", *BT_TOOLS)
if r.returncode:
    say(f"  ✗ git add failed: {r.stderr.strip()}\n  run --rollback"); sys.exit(1)
say(f"  git add: {', '.join(BT_TOOLS)}")

# ── refresh generated docs, run the tests (throw-away HOME: DEF-113) ──
env = dict(os.environ)
env["HOME"] = tempfile.mkdtemp(prefix="apply_home_")
for rel in GENERATED:
    if os.path.exists(P(rel)):
        shutil.copy2(P(rel), P(rel) + ".bak-" + FENCE)
for cmd in ([sys.executable, P("scripts/gen_repo_map.py")],
            [sys.executable, P("scripts/regression/master_suite.py"), "refresh"]):
    if os.path.exists(cmd[1]):
        r = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=300, env=env)
        say("  " + ((r.stdout + r.stderr).strip().splitlines() or [os.path.basename(cmd[1]) + " done"])[-1])
TESTS = [TIMP, TGATE]
bad = 0
for t in TESTS:
    r = subprocess.run([sys.executable, P(t)], cwd=repo, capture_output=True, text=True, timeout=600, env=env)
    last = (r.stdout + r.stderr).strip().splitlines()
    say(f"  {'✓' if r.returncode == 0 else '✗'} {t}: {last[-1] if last else ''}")
    if r.returncode:
        bad += 1
        say("\n".join(ln for ln in last if "FAIL" in ln)[:2000])
r = subprocess.run([sys.executable, P(GATE), "--repo", repo], cwd=repo, capture_output=True, text=True, env=env)
say(f"  {'✓' if r.returncode == 0 else '✗'} {GATE}: {(r.stdout + r.stderr).strip()}")
bad += 1 if r.returncode else 0
shutil.rmtree(env["HOME"], ignore_errors=True)
if bad:
    say(f"\n✗ {bad} check(s) failed — the files are written; run  python3 apply_track_bt_tools.py --rollback")
    sys.exit(1)
say(f"\n✓ {FENCE} applied. backend/app/backtest/tools/ is staged; the next release (./deploy-scalp.command) "
    f"ships the corpus sanitizer.\n  CL-23 takes effect from the commit after this one (items.py is read from HEAD).")
