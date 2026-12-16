#!/usr/bin/env python3
"""HEALTH_MEM_20261216 — TD-249: the app's memory in the support door's health answer.

`scalp-support health <machine>` now also returns memory = {rss_mb, peak_mb}: the app process's memory now and
its peak since start (Linux /proc; a Mac getrusage + ps). The nightly health task reads it with the uptime it
already had, so a slow leak or an app that has run for days shows in the report (Anbu, 16 Dec: early versions
had stale price feeds when the app was not restarted). Read-only; nothing else changes.
Tests backend/app/monitor/test_monitor_support.py (TC-SUP-0028).
Run: python3 apply_health_mem.py   ·   --rollback undoes."""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'HEALTH_MEM_20261216'
PARENT = 'SUPPORT_DOOR_20261214'
PARENT_FILE = 'backend/app/monitor/support.py'
TESTS = [
 [
  "backend",
  [
   "python3",
   "app/monitor/test_monitor_support.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "backend/app/monitor/support.py": [
  [
   "#   health    version, uptime, disk, load, Kite session, open legs, outbox,\n",
   "#   health    version, uptime, memory (# ── HEALTH_MEM_20261216 ──), disk, load, Kite session, open legs, outbox,\n",
   1
  ],
  [
   "def do_health(args: Dict[str, Any]) -> Dict[str, Any]:\n",
   "def _memory() -> Dict[str, Any]:\n    \"\"\"# ── HEALTH_MEM_20261216 ── (TD-249) the app process's memory now and its peak, in MB, for the nightly\n    health report (a slow leak shows as rss_mb climbing night after night). Linux reads /proc;\n    a Mac falls back to getrusage (peak) and ps (now); anything unreadable is left out.\"\"\"\n    out: Dict[str, Any] = {}\n    try:\n        txt = Path(\"/proc/self/status\").read_text()\n        for key, name in ((\"VmRSS\", \"rss_mb\"), (\"VmHWM\", \"peak_mb\")):\n            m = re.search(r\"^\" + key + r\":\\s+(\\d+)\\s+kB\", txt, re.M)\n            if m:\n                out[name] = round(int(m.group(1)) / 1024, 1)\n    except Exception:\n        pass\n    if \"peak_mb\" not in out:\n        try:\n            import resource\n            import sys\n            mx = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss       # bytes on a Mac, kB on Linux\n            out[\"peak_mb\"] = round(mx / (1024 * 1024 if sys.platform == \"darwin\" else 1024), 1)\n        except Exception:\n            pass\n    if \"rss_mb\" not in out:\n        try:\n            import subprocess\n            r = subprocess.run([\"ps\", \"-o\", \"rss=\", \"-p\", str(os.getpid())], capture_output=True, text=True, timeout=5)\n            out[\"rss_mb\"] = round(int(r.stdout.strip()) / 1024, 1)\n        except Exception:\n            pass\n    return out\n\n\ndef do_health(args: Dict[str, Any]) -> Dict[str, Any]:\n",
   1
  ],
  [
   "        out[\"boot_id\"], out[\"uptime_s\"] = SR.BOOT_ID, round(now - SR.STARTED_AT)\n    except Exception:\n        pass\n",
   "        out[\"boot_id\"], out[\"uptime_s\"] = SR.BOOT_ID, round(now - SR.STARTED_AT)\n    except Exception:\n        pass\n    out[\"memory\"] = _memory()   # ── HEALTH_MEM_20261216 ──\n",
   1
  ]
 ],
 "backend/app/monitor/test_monitor_support.py": [
  [
   "\nprint()\nif FAILS:\n",
   "\n# ── HEALTH_MEM_20261216 ── (TD-249) memory in the health answer\nr = ask(\"health\")\nmem = (r.get(\"data\") or {}).get(\"memory\") or {}\ncheck(\"TC-SUP-0028 health: the app's memory now and its peak in MB (rss_mb, peak_mb), peak never below now\",\n      r[\"ok\"] and mem.get(\"rss_mb\", 0) > 0 and mem.get(\"peak_mb\", 0) > 0\n      and mem[\"peak_mb\"] >= mem[\"rss_mb\"] * 0.9, mem)\n\nprint()\nif FAILS:\n",
   1
  ]
 ]
}

NEW_FILES = {}

args = sys.argv[1:]


def say(m):
    print(m, flush=True)


def die(m):
    say("✗ " + m)
    sys.exit(1)


repo = os.getcwd()
if "--repo" in args:
    repo = os.path.abspath(args[args.index("--repo") + 1])
if not os.path.isdir(os.path.join(repo, "backend")) or not os.path.isdir(os.path.join(repo, "monitor_server")):
    die(f"{repo} is not the scalp-app repo — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")


def rp(rel):
    return os.path.join(repo, rel)


def read(rel):
    with open(rp(rel), encoding="utf-8") as f:
        return f.read()


def write(rel, s):
    os.makedirs(os.path.dirname(rp(rel)), exist_ok=True)
    with open(rp(rel), "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def bak(rel):
    return rp(rel) + f".bak-{FENCE}"


def mirror(rel, s):
    """The desktop build copy (git-ignored), when that tree exists."""
    for src, dst in BUILD_COPIES.items():
        if rel.startswith(src) and os.path.isdir(rp(dst)):
            write(dst + rel[len(src):], s)


TARGETS = sorted(set(EDITS) | set(SPANS))

if "--rollback" in args:
    n = 0
    for rel in TARGETS:
        if os.path.exists(bak(rel)):
            shutil.move(bak(rel), rp(rel))
            mirror(rel, read(rel))
            n += 1
    for rel in NEW_FILES:
        if os.path.exists(rp(rel)):
            os.remove(rp(rel))
            n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

if PARENT and PARENT not in read(PARENT_FILE):
    die(f"parent fence {PARENT} not found in {PARENT_FILE}")
if all(FENCE in read(rel) for rel in TARGETS) and all(os.path.exists(rp(rel)) for rel in NEW_FILES):
    say("already applied — nothing to do")
    sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + TARGETS + list(NEW_FILES), cwd=repo, capture_output=True, text=True).stdout
dirty = [ln for ln in st.splitlines() if ln[:2].strip() and ln[:2] != "??"]
if dirty and "--force" not in args:
    die("uncommitted changes in a target file (an M is a stop sign):\n" + "\n".join(dirty) + "\n  commit or stash them, or --force")
for rel, spans in SPANS.items():
    s = read(rel)
    if FENCE in s:
        continue
    for start, end, _new in spans:
        if s.count(start) != 1 or s.count(end) != 1 or s.index(start) > s.index(end):
            die(f"{rel}: the block to replace is not where expected ({s.count(start)} start / {s.count(end)} end markers)")
for rel, eds in EDITS.items():
    s = read(rel)
    for old, new, count in eds:
        if new in s:
            continue
        if s.count(old) != count:
            die(f"{rel}: expected {count} occurrence(s) of an anchor, found {s.count(old)}:\n{old[:200]}")
say("preflight ok")

for rel in TARGETS:
    s = read(rel)
    if not os.path.exists(bak(rel)):
        shutil.copy2(rp(rel), bak(rel))
    if rel in SPANS and FENCE not in s:
        for start, end, new in SPANS[rel]:
            a, b = s.index(start), s.index(end)
            s = s[:a] + new + s[b:]
    for old, new, count in EDITS.get(rel, []):
        if new not in s:
            s = s.replace(old, new)
    write(rel, s)
    mirror(rel, s)
    say(f"  ✓ {rel}")
for rel, content in NEW_FILES.items():
    write(rel, content)
    mirror(rel, content)
    if rel.startswith("scripts/"):
        os.chmod(rp(rel), 0o755)
    say(f"  ✓ {rel} (new)")

if "--skip-tests" not in args:
    home = tempfile.mkdtemp(prefix="apply_" + FENCE.lower() + "_home_")
    env = dict(os.environ, HOME=home, USERPROFILE=home, SCALP_TEST_MODE="1", TMPDIR=home)
    failed = []
    for cwd, cmd in TESTS:
        say(f"  test {' '.join(cmd)}  (in {cwd})")
        env["PYTHONPATH"] = rp(cwd)
        r = subprocess.run([sys.executable if c == "python3" else c for c in cmd], cwd=rp(cwd), env=env,
                           capture_output=True, text=True, timeout=1200)
        if r.returncode != 0:
            failed.append(" ".join(cmd))
            say(r.stdout[-4000:] + r.stderr[-2000:])
    shutil.rmtree(home, ignore_errors=True)
    if failed:
        die("tests failed: " + ", ".join(failed) + "  (files are patched; --rollback undoes)")
    say("tests passed")

say(f"\n✓ {FENCE} applied.")
