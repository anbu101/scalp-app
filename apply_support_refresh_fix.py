#!/usr/bin/env python3
# =====================================================================
#  apply_support_refresh_fix.py  —  fence SUPPORT_REFRESH_FIX_20261215
#  (on top of SUPPORT_DOOR_20261214 / TD-217)
#
#  DEF-166 (15 Dec 2026, Anbu): on the portal's Support → Logs tab a request stayed
#  "⏳ waiting for the machine … asked 0 s ago" although the machine had answered in
#  6 s. The live refresh skips a fetch while the person is typing, and it took any
#  filled field of a `.keep` form as typing — the Logs form's Lines field holds
#  "400" from the start, so the Logs tab never refreshed. Now a field counts as
#  typing only when its value differs from its default (checkboxes: from their
#  default state). Portal only; no app change.
#
#   monitor_server/pages.py                 app.js typing(): compare with the default
#   monitor_server/test_monitor_server.py   TC-MONSRV-0106
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_support_refresh_fix.py
#  Undo:                  python3 apply_support_refresh_fix.py --rollback
#  After it: monitor_server/deploy-monitor.command
# =====================================================================
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = "SUPPORT_REFRESH_FIX_20261215"
PARENT = "SUPPORT_DOOR_20261214"
PARENT_FILE = "monitor_server/pages.py"
SERVER_TESTS = ["monitor_server/test_monitor_server.py"]

EDITS = {
    "monitor_server/pages.py": [(
        "var n=m.querySelectorAll('input[name=note],.keep input:not([type=hidden]):not([type=checkbox]),.keep textarea');"
        "for(var i=0;i<n.length;i++){if(n[i].value)return true;}\n"
        "var k=m.querySelectorAll('.keep input[type=checkbox]');for(var j=0;j<k.length;j++){if(k[j].checked)return true;}return false;}",
        "var n=m.querySelectorAll('input[name=note],.keep input:not([type=hidden]):not([type=checkbox]),.keep textarea');"
        "for(var i=0;i<n.length;i++){if(n[i].value!==n[i].defaultValue)return true;}\n"
        "var k=m.querySelectorAll('.keep input[type=checkbox]');for(var j=0;j<k.length;j++){if(k[j].checked!==k[j].defaultChecked)return true;}return false;}"
        "/* SUPPORT_REFRESH_FIX_20261215: a default value (Lines 400) is not typing */",
        1)],
    "monitor_server/test_monitor_server.py": [(
        "uv.should_exit = True\n",
        '''# ── SUPPORT_REFRESH_FIX_20261215 (DEF-166) ──
logs106 = admin.get("/machine/KEY-RAVI/support?tab=logs").text
js106 = admin.get(re.search(r'src="(/static/app\\.js[^"]*)"', logs106).group(1)).text
check("TC-MONSRV-0106 the Logs form starts with Lines = 400, and the live refresh counts a field as typing only when its "
      "value differs from its default (DEF-166: the Logs tab never refreshed, so an answer looked like 'waiting' until a reload)",
      'name="tail" value="400"' in logs106 and "n[i].value!==n[i].defaultValue" in js106
      and "k[j].checked!==k[j].defaultChecked" in js106 and "if(n[i].value)return true" not in js106, None)

uv.should_exit = True
''', 1)],
}

args = sys.argv[1:]


def say(m):
    print(m, flush=True)


def die(m):
    say("✗ " + m)
    sys.exit(1)


repo = os.getcwd()
if "--repo" in args:
    repo = os.path.abspath(args[args.index("--repo") + 1])
if not os.path.isdir(os.path.join(repo, "monitor_server")):
    die(f"{repo} is not the scalp-app repo (no monitor_server) — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")


def rp(rel):
    return os.path.join(repo, rel)


def read(rel):
    with open(rp(rel), encoding="utf-8") as f:
        return f.read()


def write(rel, s):
    with open(rp(rel), "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def bak(rel):
    return rp(rel) + f".bak-{FENCE}"


if "--rollback" in args:
    n = 0
    for rel in EDITS:
        if os.path.exists(bak(rel)):
            shutil.move(bak(rel), rp(rel))
            n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

if PARENT not in read(PARENT_FILE):
    die(f"parent fence {PARENT} not found in {PARENT_FILE} — apply apply_support_door.py first")
if all(all(new in read(rel) for _, new, _ in eds) for rel, eds in EDITS.items()):
    say("already applied — nothing to do")
    sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + list(EDITS), cwd=repo, capture_output=True, text=True).stdout
dirty = [ln for ln in st.splitlines() if ln[:2].strip() and ln[:2] != "??"]
if dirty and "--force" not in args:
    die("uncommitted changes in a target file (an M is a stop sign):\n" + "\n".join(dirty) + "\n  commit or stash them, or --force")
for rel, eds in EDITS.items():
    s = read(rel)
    for old, new, count in eds:
        if new in s:
            continue
        if s.count(old) != count:
            die(f"{rel}: expected {count} occurrence(s) of an anchor, found {s.count(old)}:\n{old[:200]}")
say("preflight ok")

for rel, eds in EDITS.items():
    s = read(rel)
    if not os.path.exists(bak(rel)):
        shutil.copy2(rp(rel), bak(rel))
    for old, new, count in eds:
        if new not in s:
            s = s.replace(old, new)
    write(rel, s)
    say(f"  ✓ {rel}")

if "--skip-tests" not in args:
    home = tempfile.mkdtemp(prefix="apply_support_refresh_fix_home_")
    env = dict(os.environ, HOME=home, USERPROFILE=home, SCALP_TEST_MODE="1", TMPDIR=home)
    failed = []
    for t in SERVER_TESTS:
        say(f"  test {t}")
        r = subprocess.run([sys.executable, os.path.basename(t)], cwd=rp(os.path.dirname(t)), env=env,
                           capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            failed.append(t)
            say(r.stdout[-3000:] + r.stderr[-2000:])
    shutil.rmtree(home, ignore_errors=True)
    if failed:
        die("tests failed: " + ", ".join(failed) + "  (files are patched; --rollback undoes)")
    say("tests passed")

say(f"\n✓ {FENCE} applied.  Deploy the portal: cd monitor_server && ./deploy-monitor.command")
