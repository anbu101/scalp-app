#!/usr/bin/env python3
# scripts/check_import_targets.py — ── TRACK_BT_TOOLS_20261206 ── (DEF-135, TD-161)
#
# Every `app.*` module that git-tracked backend code imports must itself be in git.
#
# Why: CI (GitHub Actions) builds every release from a git checkout. A module that is
# on disk but not in git — untracked, or caught by a .gitignore rule — works on the
# Mac that has it and is simply ABSENT from the release. From 2 Aug 2026 (504b1d12)
# to v12.0.46, a `.gitignore` rule `tools/` kept backend/app/backtest/tools/ out of
# git, so candle_source.py's (fail-open) import of the corpus sanitizer failed in
# every CI build and backtests ran on an unchecked corpus.
#
# Lazy imports inside functions and try blocks count: they are the ones that fail
# quietly. Relative imports are not used under backend/app and are not checked.
#
#   python3 scripts/check_import_targets.py            exit 1 and a list when a target is not in git
#   python3 scripts/check_import_targets.py --repo P
# Run by CI before PyInstaller (all three builds) and by desktop/build-scalp.sh.
# Stdlib only.
import ast
import os
import subprocess
import sys

# Imports in old code that point at modules which have never existed in the repo
# (dead code, not a packaging gap). A NEW entry here needs a reason.
KNOWN_MISSING = {
    ("backend/app/main.py", "app.trading.slot_executor"),             # legacy entry point; api_server.py is the app
    ("backend/app/marketdata/ltp_provider.py", "app.marketdata.option_tick_state"),  # guarded, module never existed
    ("backend/app/tests/dry_run_dual_option.py", "app.engine.candle_engine"),        # old manual dry run
    ("backend/app/tools/manual_sim_test.py", "app.sim.sim_price_provider"),          # old manual sim script
    ("backend/app/tools/manual_sim_test.py", "app.sim.sim_mode"),
}


def tracked_files(repo):
    r = subprocess.run(["git", "-c", "core.quotepath=false", "ls-files", "-z", "backend/app"], cwd=repo,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(f"check_import_targets: git ls-files failed: {r.stderr.strip()}")
    return {p for p in r.stdout.split("\0") if p}


def app_imports(src):
    """(line, module, name-or-None) for every absolute `app.*` import, at any depth."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name == "app" or a.name.startswith("app."):
                    yield n.lineno, a.name, None
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module and \
                (n.module == "app" or n.module.startswith("app.")):
            for a in n.names:
                yield n.lineno, n.module, a.name


def module_files(mod):
    base = "backend/" + mod.replace(".", "/")
    return (base + ".py", base + "/__init__.py")


def problems(repo):
    tracked = tracked_files(repo)
    out = []
    for p in sorted(tracked):
        if not p.endswith(".py"):
            continue
        try:
            src = open(os.path.join(repo, p), encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for line, mod, name in app_imports(src):
            cands = [mod] + ([f"{mod}.{name}"] if name and name != "*" else [])
            for i, m in enumerate(cands):
                files = module_files(m)
                if any(f in tracked for f in files):
                    continue
                on_disk = [f for f in files if os.path.exists(os.path.join(repo, f))]
                if i == 1 and not on_disk:
                    continue            # `from app.x import name`: name is an attribute, not a module
                if not on_disk and (p, m) in KNOWN_MISSING:
                    continue
                why = (f"{on_disk[0]} is on disk but NOT in git (untracked or .gitignored) — "
                       f"CI builds from git and ships without it" if on_disk
                       else "no such module in git — a CI build cannot import it")
                out.append(f"{p}:{line}: imports {m}: {why}")
    return out


def main(argv):
    repo = os.path.abspath(argv[argv.index("--repo") + 1]) if "--repo" in argv else os.getcwd()
    bad = problems(repo)
    if bad:
        print("IMPORT TARGETS NOT IN GIT — a release built from git would lack these modules:")
        for b in bad:
            print("  " + b)
        print("Fix: git add the module (narrow the .gitignore rule that hides it), or remove the import.")
        return 1
    print("import targets: every app.* module imported by tracked backend code is in git")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
