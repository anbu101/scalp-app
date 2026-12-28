#!/usr/bin/env python3
# scripts/hooks/strategy_list_refresh.py
# ── LICENSE_STRATEGY_LIST_20261228 ── (TD-391, DEF-351)
#
# pre-commit hook: License Admin's strategy list and settings templates are made from the app. When a commit leaves
# them behind (a new strategy, a changed default), they are written again and the commit stops with what to stage.
# Like repo-map-refresh it never runs `git add` itself (HOOK_NO_ADD_20261126). A generator that breaks stops the
# commit too: a strategy missing from License Admin is only seen on the day someone should get it.
import os
import subprocess
import sys

FILES = "license_server/strategy_list.json license_server/strategy_defaults.json"


def main():
    root = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip() or os.getcwd()
    gen = os.path.join(root, "license_server", "gen_strategy_defaults.py")
    if not os.path.exists(gen):
        return 0
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, gen, "--check"], cwd=root, capture_output=True, text=True, env=env)
    if r.returncode == 0:
        return 0
    if r.stdout.startswith("stale: "):
        w = subprocess.run([sys.executable, gen], cwd=root, capture_output=True, text=True, env=env)
        if w.returncode == 0:
            print("License Admin's strategy list was behind the app; written again. Stage it and commit again:\n"
                  f"  git add {FILES} && git commit ...")
            return 1
        r = w
    print("The strategy list could not be made from the app (license_server/gen_strategy_defaults.py):\n"
          + (r.stderr or r.stdout).strip()[-800:])
    return 1


if __name__ == "__main__":
    sys.exit(main())
