#!/usr/bin/env python3
# scripts/test_precommit_hooks.py  — ── PRECOMMIT_20261117 ── (TD-042) TC-HOOKS-0001…0028, 0043, 0048…0049
# PUSH_ANYTIME_20261118: market-hours push hook removed — TC-HOOKS-0016…0021 retired.
# MASTER_SUITE_20261122: TC-HOOKS-0026/0027 count the master-suite-refresh hook (6 hooks, 5 local).
# UI_STANDARD_20261225 (TD-366): TC-HOOKS-0050…0061, the ui-standard hook; 0026/0027 count it (7 hooks, 6 local).
# LICENSE_STRATEGY_LIST_20261228 (TD-391): 0026/0027 count the strategy-list-refresh hook (8 hooks, 7 local).
# HOOK_NO_ADD_20261126 (DEF-060): TC-HOOKS-0022 now wants the refresh left unstaged + exit 1; TC-HOOKS-0048/0049 new.
#
# Unit checks of the three local hooks and the config, in throw-away folders and
# git repos (never this repo's index). The pre-commit framework itself is not
# needed here.   python3 scripts/test_precommit_hooks.py   (stdlib; exit 1 on a failure)
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
H = os.path.join(ROOT, "scripts", "hooks")
F = 0
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def chk(tc, msg, ok, info=""):
    global F
    print(("  ok   " if ok else "  FAIL ") + f"{tc} {msg}" + ("" if ok else f"  -> {info}"))
    F += 0 if ok else 1


def run(script, *args, cwd=None, env=None):
    r = subprocess.run([sys.executable, os.path.join(H, script), *args], cwd=cwd or ROOT,
                       env=dict(ENV, **(env or {})), capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


def git(d, *a):
    r = subprocess.run(["git", *a], cwd=d, env=ENV, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


def put(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


# ── forbidden files ──────────────────────────────────────────────────
rc, out = run("check_forbidden_files.py", "backend/app/x.py", "frontend/src/App.jsx", "README.md")
chk("TC-HOOKS-0001", "ordinary files pass the backup-file check", rc == 0 and out == "", out)
rc, out = run("check_forbidden_files.py", "backend/app/x.py", "backend/app/api_server.py.bak-FOO_20261117")
chk("TC-HOOKS-0002", "a .bak-<FENCE> file is refused and named", rc == 1 and "api_server.py.bak-FOO_20261117" in out
    and "x.py" not in out.split("must not")[1].split("Unstage")[0], out)
rc, out = run("check_forbidden_files.py", "backend/app/x.py.staging-ABC")
chk("TC-HOOKS-0003", "a .staging-* file is refused", rc == 1 and "staging copy" in out, out)
rc, out = run("check_forbidden_files.py", "backend/app/__pycache__/x.cpython-310.pyc")
chk("TC-HOOKS-0004", "a file under __pycache__/ is refused", rc == 1 and "__pycache__" in out, out)
rc, out = run("check_forbidden_files.py", "frontend/src/.DS_Store", ".DS_Store")
chk("TC-HOOKS-0005", "a .DS_Store anywhere is refused (both listed)", rc == 1 and out.count(".DS_Store") >= 3, out)
rc, out = run("check_forbidden_files.py", "backup.py", "docs/staging_notes.md", "my.bak.py", "pycache_tools.py",
              "DS_Store.md", "config.json.bak")
chk("TC-HOOKS-0006", "look-alike names (backup.py, my.bak.py, staging_notes.md, DS_Store.md …) pass", rc == 0, out)

# ── dual tree ────────────────────────────────────────────────────────
d = tempfile.mkdtemp(prefix="dualtree_")
git(d, "init", "-q")
put(d, "backend/app/a.py", "A\n")
put(d, "frontend/src/App.jsx", "J\n")
rc, out = run("check_dual_tree.py", "--root", d, "backend/app/a.py", "frontend/src/App.jsx")
chk("TC-HOOKS-0007", "no build copies on the machine (fresh clone / CI): passes, compares nothing", rc == 0, out)
rc, out = run("check_dual_tree.py", "--root", d, "--full")
chk("TC-HOOKS-0008", "--full with no build copies says so and passes", rc == 0 and "no build copy" in out, out)
put(d, "desktop/src-tauri/backend/app/a.py", "A\n")
put(d, "desktop/src-tauri/frontend/src/App.jsx", "J\n")
rc, out = run("check_dual_tree.py", "--root", d, "backend/app/a.py", "frontend/src/App.jsx")
chk("TC-HOOKS-0009", "identical build copies pass", rc == 0 and out == "", out)
put(d, "desktop/src-tauri/backend/app/a.py", "A changed\n")
rc, out = run("check_dual_tree.py", "--root", d, "backend/app/a.py", "frontend/src/App.jsx")
chk("TC-HOOKS-0010", "a backend file that differs from its copy fails and is named",
    rc == 1 and "backend/app/a.py  — differs" in out and "App.jsx" not in out, out)
put(d, "desktop/src-tauri/backend/app/a.py", "A\n")
put(d, "backend/app/new.py", "N\n")
rc, out = run("check_dual_tree.py", "--root", d, "backend/app/new.py")
chk("TC-HOOKS-0011", "a new backend file not yet in the copy fails ('missing in the build copy')",
    rc == 1 and "new.py  — missing" in out, out)
put(d, "frontend/src/App.jsx", "J2\n")
rc, out = run("check_dual_tree.py", "--root", d, "frontend/src/App.jsx")
chk("TC-HOOKS-0012", "a frontend file that differs from desktop/src-tauri/frontend fails",
    rc == 1 and "frontend/src/App.jsx  — differs" in out, out)
put(d, "frontend/src/App.jsx", "J\n")
rc, out = run("check_dual_tree.py", "--root", d, "frontend/node_modules/x/index.js", "frontend/build/main.js",
              "backend/app/a.py.bak-X_20261117", "docs/readme.md", "backend/main.py")
chk("TC-HOOKS-0013", "node_modules/, build/, .bak-* and paths outside the two trees are not compared", rc == 0, out)
os.remove(os.path.join(d, "backend/app/new.py"))
put(d, "backend/app/gone.py", "G\n")
put(d, "desktop/src-tauri/backend/app/gone.py", "G\n")
git(d, "add", "backend/app/gone.py")
git(d, "commit", "-q", "-m", "base")
git(d, "rm", "-q", "backend/app/gone.py")
rc, out = run("check_dual_tree.py", "--root", d)
chk("TC-HOOKS-0014", "a staged deletion whose copy is still there fails (copy path named)",
    rc == 1 and "desktop/src-tauri/backend/app/gone.py  — still in the build copy" in out, out)
os.remove(os.path.join(d, "desktop/src-tauri/backend/app/gone.py"))
put(d, "desktop/src-tauri/backend/app/extra.py", "E\n")
put(d, "desktop/src-tauri/frontend/src/App.jsx", "J-old\n")
rc, out = run("check_dual_tree.py", "--root", d, "--full")
chk("TC-HOOKS-0015", "--full lists both ways: copy-only files and differing files",
    rc == 1 and "extra.py  — in the build copy only" in out and "frontend/src/App.jsx  — differs" in out, out)
shutil.rmtree(d, ignore_errors=True)

# ── REPO_MAP refresh ─────────────────────────────────────────────────
STUB = ("import os, sys\nroot = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
        "mp = os.path.join(root, 'REPO_MAP.md')\n"
        "if os.path.exists(os.path.join(root, 'crash')): sys.exit(2)\n"
        "want = 'fresh ' + open(os.path.join(root, 'src.txt')).read()\n"
        "if '--check' in sys.argv: sys.exit(0 if os.path.exists(mp) and open(mp).read() == want else 1)\n"
        "open(mp, 'w').write(want)\n")
d = tempfile.mkdtemp(prefix="rmref_")
git(d, "init", "-q")
put(d, "scripts/gen_repo_map.py", STUB)
put(d, "src.txt", "v1\n")
put(d, "REPO_MAP.md", "fresh v1\n")
git(d, "add", "-A")
git(d, "commit", "-q", "-m", "base")
put(d, "src.txt", "v2\n")
git(d, "add", "src.txt")
rc, out = run("repo_map_refresh.py", cwd=d)
_, staged = git(d, "diff", "--cached", "--name-only")
chk("TC-HOOKS-0022", "stale REPO_MAP.md is regenerated in the working tree, NOT staged, and the commit stops "
    "(exit 1) with 'git add REPO_MAP.md and commit again' (HOOK_NO_ADD_20261126)",
    rc == 1 and "git add REPO_MAP.md" in out and "REPO_MAP.md" not in staged
    and open(os.path.join(d, "REPO_MAP.md")).read() == "fresh v2\n", (rc, out, staged))
git(d, "add", "REPO_MAP.md")
git(d, "commit", "-q", "-m", "c2")
rc, out = run("repo_map_refresh.py", cwd=d)
chk("TC-HOOKS-0023", "current REPO_MAP.md: nothing staged, nothing printed", rc == 0 and out == "", out)
put(d, "crash", "1")
rc, out = run("repo_map_refresh.py", cwd=d)
chk("TC-HOOKS-0024", "a failing generator warns and does not block (exit 0)", rc == 0 and "WARNING" in out, out)
os.remove(os.path.join(d, "scripts/gen_repo_map.py"))
rc, out = run("repo_map_refresh.py", cwd=d)
chk("TC-HOOKS-0025", "no generator in the checkout: silent no-op", rc == 0 and out == "", out)
shutil.rmtree(d, ignore_errors=True)


# ── HOOK_NO_ADD_20261126 (DEF-060): REPO_MAP.md stale AND with unstaged edits ──
def _map_repo(prefix):
    d = tempfile.mkdtemp(prefix=prefix)
    git(d, "init", "-q")
    put(d, "scripts/gen_repo_map.py", STUB)
    shutil.copy(os.path.join(H, "repo_map_refresh.py"), os.path.join(d, "scripts", "repo_map_refresh.py"))
    put(d, "src.txt", "v1\n")
    put(d, "REPO_MAP.md", "fresh v1\n")
    put(d, ".gitignore", ".pc/\n")
    git(d, "add", "-A")
    git(d, "commit", "-q", "-m", "base")
    put(d, "src.txt", "v2\n")
    git(d, "add", "src.txt")
    with open(os.path.join(d, "REPO_MAP.md"), "a") as f:
        f.write("my unstaged edit\n")
    return d


d = _map_repo("rmdirty_")
_, idx_before = git(d, "ls-files", "-s", "REPO_MAP.md")
rc, out = run("repo_map_refresh.py", cwd=d)
_, idx_after = git(d, "ls-files", "-s", "REPO_MAP.md")
chk("TC-HOOKS-0048", "stale map with unstaged edits: the hook leaves the index alone (REPO_MAP.md's staged blob "
    "unchanged) and stops the commit", rc == 1 and idx_before == idx_after and idx_before.strip() != "",
    (rc, out, idx_before, idx_after))
shutil.rmtree(d, ignore_errors=True)

_pc = shutil.which("pre-commit")
if not _pc:
    print("  skip TC-HOOKS-0049 (pre-commit not installed: pip install pre-commit)")
else:
    d = _map_repo("rmpc_")
    put(d, ".pre-commit-config.yaml", "repos:\n  - repo: local\n    hooks:\n      - id: repo-map-refresh\n"
        "        name: REPO_MAP.md current\n        entry: python3 scripts/repo_map_refresh.py\n"
        "        language: system\n        always_run: true\n        pass_filenames: false\n")
    pcenv = dict(PRE_COMMIT_HOME=os.path.join(d, ".pc"))
    git(d, "add", ".pre-commit-config.yaml")
    subprocess.run([_pc, "install"], cwd=d, env=dict(ENV, **pcenv), capture_output=True, text=True, timeout=120)
    r = subprocess.run(["git", "commit", "-m", "c2"], cwd=d, env=dict(ENV, **pcenv), capture_output=True,
                       text=True, timeout=300)
    _, log = git(d, "log", "--oneline")
    wt = open(os.path.join(d, "REPO_MAP.md")).read()
    chk("TC-HOOKS-0049", "real pre-commit, stale map + unstaged REPO_MAP.md edits: the commit is refused and the "
        "unstaged edits are still in the working tree (not only in pre-commit's cache)",
        r.returncode != 0 and len(log.strip().splitlines()) == 1 and "my unstaged edit" in wt
        and "patch does not apply" not in r.stdout + r.stderr, (r.returncode, r.stdout[-600:], r.stderr[-600:], wt))
    shutil.rmtree(d, ignore_errors=True)

# ── UI standard ── UI_STANDARD_20261225 (TD-366) ─────────────────────
UI, SRC = "check_ui_standard.py", "frontend/src/"
d = tempfile.mkdtemp(prefix="uistandard_")
git(d, "init", "-q")
TABLES = [SRC + "strategies/registry.js", SRC + "strategies/displayNames.js", SRC + "components/panel/models.js",
          "backend/app/config/strategy_display.py", "monitor_server/strategies.py", "backend/app/api/vet_state_routes.py"]
REAL = {rel: open(os.path.join(ROOT, rel), encoding="utf-8").read() for rel in TABLES}
for rel, text in REAL.items():
    put(d, rel, text)
put(d, SRC + "pages/Old.jsx", 'const a = { color: "#ff0000", fontSize: 9 };\nconst b = 1;\n')
git(d, "add", "-A"); git(d, "commit", "-qm", "base")


def ui(rel, text):
    """The hook's answer to one file staged with this text; afterwards everything is as before."""
    put(d, rel, text); git(d, "add", "-A")
    rc, out = run(UI, "--root", d)
    if git(d, "cat-file", "-e", "HEAD:" + rel)[0]:
        git(d, "rm", "-qf", rel)
    else:
        git(d, "checkout", "-q", "HEAD", "--", rel)
    return rc, out


N = SRC + "pages/New.jsx"
chk("TC-HOOKS-0050", "ui-standard: the strategies of this repo have all their places, older lines are not counted",
    run(UI, "--root", ROOT)[0] == 0 and run(UI, "--root", d) == (0, ""), run(UI, "--root", ROOT))
BAD = {"fixed colour": ['const s = { color: "#ff0000" };', 'const s = { border: "1px solid #abc" };', 'const s = { background: "rgba(0,0,0,.4)" };'],
       "money by hand": ["return <b>₹{v}</b>;", "const t = `₹${v}`;", 'const t = "₹" + v;', 'const f = new Intl.NumberFormat("en-IN");', "const t = `\\u20B9${v}`;"],
       "day or time by hand": ["d.toLocaleTimeString();", 'd.toLocaleDateString("en-IN");', 'new Intl.DateTimeFormat("en-IN");'],
       "letters under 11 px": ["const s = { fontSize: 10 };", "const s = { fontSize: 9.5, top: 1 };", 'const s = { fontSize: "10px" };'],
       "browser question box": ['if (window.confirm("Sure?")) go();', 'alert("x");'],
       "transparency glued to a colour": ["const s = { background: `${colors.danger}40` };", 'const s = { background: colors.loss + "22" };']}
got = {k: [ui(N, line + "\n") for line in v] for k, v in BAD.items()}
miss = [(k, i, r) for k, v in got.items() for i, r in enumerate(v) if r[0] != 1 or k not in r[1] or "New.jsx:1" not in r[1]]
chk("TC-HOOKS-0051", "ui-standard: a new line with a fixed colour, money, day or time by hand, small letters, a browser box or a glued "
    "transparency is refused, each with its file, line and what to use", not miss and "fmtMoney" in got["money by hand"][0][1], miss)
FINE = """import { Money } from "../components/kit/ui";
// the old page had color: "#ff0000" and alert("x")
/* fontSize: 9 */
{/* ₹{v} */}
const s = { color: colors.loss, background: alpha(colors.loss, 12), fontSize: 11, width: 9, href: "#top" };
const big = { fontSize: 100 }, t = "TD #1234", what = onConfirm(1), u = props.confirm(2);
const w = { color: "var(--c-on-warning, #1a1204)", boxShadow: "0 12px 40px rgba(0,0,0,0.45)" }, back = { background: alpha("#000000", 60) };
const strike = (25550).toLocaleString("en-IN");
const say = <p>From ₹1 lakh up. <Money v={v} /></p>;
"""
r = ui(N, FINE)
chk("TC-HOOKS-0052", "ui-standard: the shared parts, comments, an anchor, a number with #, own functions called confirm, a strike, a black shadow and a fixed ₹ amount pass", r == (0, ""), r)
r, r2 = ui(N, 'const s = { color: "#ff0000" };   // ui-ok: the broker\'s own logo colour\n'), ui(N, 'const s = { color: "#ff0000" };   // ui-ok:\n')
chk("TC-HOOKS-0053", "ui-standard: an exception with its reason passes, one without a reason is refused", r[0] == 0 and r2[0] == 1, (r, r2))
r = ui(SRC + "pages/Old.jsx", 'const b = 2;\nconst a = { color: "#ff0000", fontSize: 9 };\n')
r2 = ui(SRC + "pages/Old.jsx", 'const a = { color: "#ff0000", fontSize: 9 };\nconst c = { color: "#ff0000", fontSize: 9 };\nconst b = 1;\n')
chk("TC-HOOKS-0054", "ui-standard: an old line that is moved passes, a second copy of it is refused", r[0] == 0 and r2[0] == 1 and "Old.jsx:2" in r2[1], (r, r2))
r, r2 = ui("monitor_server/new_page.py", 'def f(v):\n    return f"₹{v}"\n'), ui("monitor_server/test_new_page.py", 'X = f"₹{1}"\n')
chk("TC-HOOKS-0055", "ui-standard: money by hand on a Fleet Monitor page is refused, a test file passes", r[0] == 1 and "money()" in r[1] and r2[0] == 0, (r, r2))
r, r2, r3 = ui(SRC + "tokens.js", 'export const red = "#ff0000";\n'), ui(SRC + "components/kit/format.js", 'const f = new Intl.NumberFormat("en-IN");\n'), ui(SRC + "pages/a.test.js", 'alert("#ff0000");\n')
chk("TC-HOOKS-0056", "ui-standard: the home of the colours, the home of the formats and a test file pass", (r[0], r2[0], r3[0]) == (0, 0, 0), (r, r2, r3))
r = ui(TABLES[0], REAL[TABLES[0]].replace("STRATEGY_REGISTRY = [", 'STRATEGY_REGISTRY = [\n  {\n    id: "NEW_V1",\n  },', 1))
chk("TC-HOOKS-0057", "ui-standard: a new strategy without names, colour, code name for Telegram and the Fleet Monitor, and panel adapter is refused, all five named",
    r[0] == 1 and r[1].count("NEW_V1 lacks") == 5, r)
r = [ui(TABLES[1], re.sub(r'  VET_V1: +\{.*\n', "", REAL[TABLES[1]], count=1)), ui(TABLES[1], REAL[TABLES[1]].replace('VET_V1: "#', 'XYZ_V1: "#', 1)),
     ui(TABLES[2], REAL[TABLES[2]].replace("VET_V1: velvet, ", "", 1)), ui(TABLES[4], REAL[TABLES[4]].replace('"VET_V1"', '"XYZ_V1"', 1))]
chk("TC-HOOKS-0058", "ui-standard: a strategy that loses its name, colour, panel or code name is refused, that one thing named",
    [(x[0], x[1].count("VET_V1 lacks")) for x in r] == [(1, 1)] * 4, r)
r = ui(TABLES[5], REAL[TABLES[5]].replace("@for_licence", "# @for_licence"))
r2 = ui("backend/app/api/new_state_routes.py", "@router.get('/x')\ndef x():\n    return {}\n")
chk("TC-HOOKS-0059", "ui-standard: a strategy's state route that is not under @for_licence is refused", r[0] == 1 and "vet_state_routes" in r[1] and r2[0] == 1 and "new_state_routes" in r2[1], (r, r2))
r = ui(TABLES[2], REAL[TABLES[2]].replace("ADAPTER = {", "ADAPTERS = {", 1))
chk("TC-HOOKS-0060", "ui-standard: a table the hook cannot find any more is refused and said, not taken as fine", r[0] == 1 and "cannot be checked" in r[1], r)
rc, out = run(UI, "--root", d, "--all")
chk("TC-HOOKS-0061", "ui-standard --all counts the older lines and refuses nothing", rc == 0 and "fixed colour" in out and "letters under 11 px" in out, out)
shutil.rmtree(d, ignore_errors=True)

# ── config ───────────────────────────────────────────────────────────
cfg = open(os.path.join(ROOT, ".pre-commit-config.yaml"), encoding="utf-8").read()
ids = re.findall(r"^\s*- id:\s*(\S+)", cfg, re.M)
want = ["ruff-check", "no-backup-files", "dual-tree-parity", "repo-map-refresh", "strategy-list-refresh", "master-suite-refresh",  # MASTER_SUITE_20261122, LICENSE_STRATEGY_LIST_20261228
        "ui-standard", "reliability-checklist"]   # UI_STANDARD_20261225
chk("TC-HOOKS-0026", ".pre-commit-config.yaml has the eight hooks, ruff pinned, commit + commit-msg hooks installed, "
    "nothing on push, the checklist on commit-msg only",
    ids == want and re.search(r"rev:\s*v\d+\.\d+\.\d+", cfg) is not None
    and "default_install_hook_types: [pre-commit, commit-msg]" in cfg and "default_stages: [pre-commit]" in cfg
    and "pre-push" not in cfg and re.findall(r"^\s+stages:\s*(\[.*\])", cfg, re.M) == ["[commit-msg]"]
    and re.search(r"id: reliability-checklist(?:.|\n)*?stages: \[commit-msg\]", cfg) is not None
    and not re.search(r"args:.*--fix", cfg), ids)
local = re.findall(r"entry:\s*python3? (scripts/hooks/\S+)", cfg)   # MASTER_SUITE_20261122, UI_STANDARD_20261225: 7 local hooks with LICENSE_STRATEGY_LIST_20261228
chk("TC-HOOKS-0027", "every local hook runs a stdlib script under scripts/hooks/ (not tools/) that exists",
    len(local) == 7 and all(os.path.exists(os.path.join(ROOT, p)) for p in local)
    and "language: python" in cfg and "tools/" not in cfg, local)
chk("TC-HOOKS-0043", "no market-hours push hook left: scripts/hooks/market_hours_push.py is gone (PUSH_ANYTIME_20261118)",
    not os.path.exists(os.path.join(H, "market_hours_push.py")))
rt = open(os.path.join(ROOT, "ruff.toml"), encoding="utf-8").read()
sel = re.findall(r'"([A-Z]+\d*)",\s*#', rt)
chk("TC-HOOKS-0028", "ruff.toml selects errors only (E9, F63, F7, F82), no fixing, no baselined file "
    "(TEST_TREE_CLEANUP_20261126: the orphaned brokers/zerodha.py was deleted, DEF-045)",
    sel == ["E9", "F63", "F7", "F82"] and "force-exclude = true" in rt
    and re.findall(r'^"([^"]+)" = \[', rt, re.M) == [] and "per-file-ignores" not in rt, (sel, rt[-200:]))

print("\n" + ("ALL PRE-COMMIT HOOK CHECKS PASSED" if F == 0 else f"{F} FAILURES"))
sys.exit(1 if F else 0)
