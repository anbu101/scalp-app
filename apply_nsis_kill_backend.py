#!/usr/bin/env python3
# =====================================================================
#  apply_nsis_kill_backend.py  —  fence NSIS_KILL_BACKEND_20261206
#
#  Windows installer failed with "Error opening file for writing:
#  ...\Scalp\backend\_internal\_asyncio.pyd": the old scalp-backend.exe still
#  had the file loaded. The in-app updater stops the backend first, but a
#  hand-run setup .exe (or a backend that is not the port-47321 listener) was
#  never covered. Now the installer itself stops it.
#
#   desktop/src-tauri/windows/hooks.nsh   NEW  NSIS_HOOK_PREINSTALL / PREUNINSTALL:
#                                              taskkill scalp-backend.exe + Scalp.exe, wait
#   desktop/src-tauri/tauri.conf.json     bundle.windows.nsis.installerHooks
#
#  Run ONLY this script:   cd ~/dev/scalp-app && python3 apply_nsis_kill_backend.py
#  Options: --repo PATH  --allow-dirty  --rollback
# =====================================================================
import json, os, shutil, subprocess, sys

FENCE = "NSIS_KILL_BACKEND_20261206"
CONF = "desktop/src-tauri/tauri.conf.json"
HOOK = "desktop/src-tauri/windows/hooks.nsh"

HOOK_TEXT = r"""; >>> NSIS_KILL_BACKEND_20261206 BEGIN <<<
; The old backend (scalp-backend.exe) keeps its .pyd/.dll files open, so the
; installer cannot overwrite them ("Error opening file for writing: ..._asyncio.pyd").
; Stop it (and the app, which would restart it) before any file is copied.
; /T also ends child processes. Errors are ignored: not running is the normal case.
!macro SCALP_KILL_RUNNING
  nsExec::Exec 'taskkill /F /T /IM scalp-backend.exe'
  Pop $0
  nsExec::Exec 'taskkill /F /T /IM Scalp.exe'
  Pop $0
  ; let Windows release the file locks
  Sleep 2500
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro SCALP_KILL_RUNNING
!macroend

!macro NSIS_HOOK_POSTINSTALL
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro SCALP_KILL_RUNNING
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
!macroend
; >>> NSIS_KILL_BACKEND_20261206 END <<<
"""

OLD = '''      "timestampUrl": "",
      "wix": {
        "language": "en-US"
      }
    }'''
NEW = '''      "timestampUrl": "",
      "wix": {
        "language": "en-US"
      },
      "nsis": {
        "installerHooks": "./windows/hooks.nsh"
      }
    }'''


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isfile(os.path.join(repo, CONF)):
    alt = os.path.expanduser("~/dev/scalp-app")
    if os.path.isfile(os.path.join(alt, CONF)):
        repo = alt
    else:
        die(f"{repo} is not the scalp-app repo (no {CONF}) — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")
conf_p, hook_p = os.path.join(repo, CONF), os.path.join(repo, HOOK)
bak = conf_p + ".bak-" + FENCE

if "--rollback" in args:
    n = 0
    if os.path.exists(bak):
        shutil.copy2(bak, conf_p)
        os.remove(bak)
        n += 1
    if os.path.exists(hook_p) and FENCE in open(hook_p, encoding="utf-8").read():
        os.remove(hook_p)
        n += 1
        try:
            os.rmdir(os.path.dirname(hook_p))
        except OSError:
            pass
    say(f"rolled back {n} file(s)")
    sys.exit(0)

conf = open(conf_p, encoding="utf-8").read()
have_hook = os.path.exists(hook_p)
if '"installerHooks"' in conf and have_hook and FENCE in open(hook_p, encoding="utf-8").read():
    say("✓ already applied — nothing to do")
    sys.exit(0)
if conf.count(OLD) != 1:
    die(f"{CONF}: bundle.windows block not as expected (changed since v12.0.44?)")
if have_hook:
    die(f"{HOOK} already exists and is not ours")

if "--allow-dirty" not in args:
    try:
        st = subprocess.run(["git", "status", "--porcelain", "--", CONF], cwd=repo,
                            capture_output=True, text=True, timeout=30).stdout
        if any(l[:2].strip() and not l.startswith("??") for l in st.splitlines()):
            die(f"uncommitted changes on {CONF} (re-run with --allow-dirty to override)")
    except FileNotFoundError:
        say("  (git not found — skipping the status check)")

new_conf = conf.replace(OLD, NEW)
try:
    d = json.loads(new_conf)
except ValueError as e:
    die(f"patched {CONF} is not valid JSON: {e}")
assert d["bundle"]["windows"]["nsis"]["installerHooks"] == "./windows/hooks.nsh"

shutil.copy2(conf_p, bak)
os.makedirs(os.path.dirname(hook_p), exist_ok=True)
with open(hook_p, "w", encoding="utf-8", newline="\n") as f:
    f.write(HOOK_TEXT)
with open(conf_p, "w", encoding="utf-8", newline="\n") as f:
    f.write(new_conf)

say(f"\n✓ {FENCE} applied (2 files). Takes effect in the next release build; it cannot help")
say("  the install that is failing now (that one runs the OLD installer).")
say("  Undo: python3 apply_nsis_kill_backend.py --rollback")
