#!/usr/bin/env python3
"""PHONE_FIT_20261215 — pages that did not fit a phone, from a check on Anbu's iPhone (TD-233).

Settings: the Iron Condor V2, TMA V1 and TMA V2 leg grids squeezed each input to ~50 px, so "10" read "1" and "0" read "C";
their columns now keep a readable width and the grid scrolls sideways on a phone. Analytics: the date-range and the
Trades / Equity Curve / ... strips ran past their card; they now scroll sideways inside it. The phone's bell scrolls
away with the page header instead of sitting over the cards. Test: frontend/scripts/test_phone_fit.mjs (TC-PHONE-0001..0003).
Usage: python3 apply_phone_fit.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'PHONE_FIT_20261215'
PARENT = 'SETUP_SCREEN_20261215'
PARENT_FILE = 'frontend/src/App.jsx'
TESTS = [
 [
  ".",
  [
   "node",
   "frontend/scripts/test_phone_fit.mjs"
  ]
 ],
 [
  ".",
  [
   "node",
   "frontend/scripts/test_setup_logic.mjs"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "frontend/src/pages/Settings.jsx": [
  [
   "<div style={{ display: \"grid\", gridTemplateColumns: \"56px 62px 1fr 1fr 1fr 1fr\", gap: 6, alignItems: \"center\", fontSize: 11 }}>",
   "<div style={{ display: \"grid\", gridTemplateColumns: \"56px 62px minmax(64px, 1fr) minmax(64px, 1fr) minmax(122px, 1fr) minmax(122px, 1fr)\", gap: 6, alignItems: \"center\", fontSize: 11, overflowX: \"auto\", paddingBottom: 2 /* ── PHONE_FIT_20261215 ── */ }}>",
   1
  ],
  [
   "<div style={{ display: \"grid\", gridTemplateColumns: \"72px 1fr 1fr 1fr 1fr\", gap: 6, alignItems: \"center\", fontSize: 11 }}>",
   "<div style={{ display: \"grid\", gridTemplateColumns: \"72px minmax(64px, 1fr) minmax(64px, 1fr) minmax(126px, 1fr) minmax(126px, 1fr)\", gap: 6, alignItems: \"center\", fontSize: 11, overflowX: \"auto\", paddingBottom: 2 /* ── PHONE_FIT_20261215 ── */ }}>",
   2
  ]
 ],
 "frontend/src/pages/Analytics.jsx": [
  [
   "<div style={{ display: \"flex\", gap: 2, background: C.bg, padding: 3, borderRadius: 7, border: `1px solid ${C.borderDim}` }}>",
   "<div style={{ display: \"flex\", gap: 2, background: C.bg, padding: 3, borderRadius: 7, border: `1px solid ${C.borderDim}`, maxWidth: \"100%\", overflowX: \"auto\" /* ── PHONE_FIT_20261215 ── */ }}>",
   1
  ],
  [
   "            border: `1px solid ${C.border}`, width: \"fit-content\",\n          }}>\n            {[\n              [\"trades\",",
   "            border: `1px solid ${C.border}`, width: \"fit-content\", maxWidth: \"100%\", overflowX: \"auto\",   /* ── PHONE_FIT_20261215 ── */\n          }}>\n            {[\n              [\"trades\",",
   1
  ]
 ],
 "frontend/src/App.jsx": [
  [
   "function MobileNotificationBell() {\n  return (\n    <div style={{\n      position: \"fixed\",\n",
   "function MobileNotificationBell() {\n  return (\n    <div style={{\n      position: \"absolute\",   // ── PHONE_FIT_20261215 ── scrolls away with the page header instead of covering cards\n",
   1
  ]
 ]
}

NEW_FILES = {
 "frontend/scripts/test_phone_fit.mjs": "// PHONE_FIT_20261215 — TD-233: pages read on a phone (checked on Anbu's iPhone 15 Dec 2026).\n// Static checks on the layout rules that make each one fit; run: node frontend/scripts/test_phone_fit.mjs\nimport { readFileSync } from \"node:fs\";\nimport { dirname, join } from \"node:path\";\nimport { fileURLToPath } from \"node:url\";\nconst SRC = join(dirname(fileURLToPath(import.meta.url)), \"..\", \"src\");\nconst read = (p) => readFileSync(join(SRC, p), \"utf8\");\nlet pass = 0, fail = 0;\nconst tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); }\n  catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };\nconst ok = (c, m) => { if (!c) throw new Error(m); };\n\nconst settings = read(\"pages/Settings.jsx\");\ntc(\"TC-PHONE-0001\", \"Settings leg grids keep every input readable and scroll sideways on a phone\", () => {\n  ok(!settings.includes('gridTemplateColumns: \"56px 62px 1fr 1fr 1fr 1fr\"'), \"IC leg grid still squeezes to 1fr\");\n  ok(!settings.includes('gridTemplateColumns: \"72px 1fr 1fr 1fr 1fr\", gap: 6'), \"TMA / TMA2 leg grid still squeezes to 1fr\");\n  const ic = settings.match(/gridTemplateColumns: \"56px 62px minmax\\(64px, 1fr\\) minmax\\(64px, 1fr\\) minmax\\(122px, 1fr\\) minmax\\(122px, 1fr\\)\"[^}]*overflowX: \"auto\"/g) || [];\n  const tm = settings.match(/gridTemplateColumns: \"72px minmax\\(64px, 1fr\\) minmax\\(64px, 1fr\\) minmax\\(126px, 1fr\\) minmax\\(126px, 1fr\\)\"[^}]*overflowX: \"auto\"/g) || [];\n  ok(ic.length === 1, `IC leg grid: ${ic.length}`);\n  ok(tm.length === 2, `TMA V1 + TMA V2 leg grids: ${tm.length}`);\n});\nconst an = read(\"pages/Analytics.jsx\");\ntc(\"TC-PHONE-0002\", \"Analytics date-range and view tabs stay inside their card and scroll sideways\", () => {\n  ok(/gap: 2, background: C\\.bg, padding: 3, borderRadius: 7, border: `1px solid \\$\\{C\\.borderDim\\}`, maxWidth: \"100%\", overflowX: \"auto\"/.test(an), \"date-range strip\");\n  ok(/width: \"fit-content\", maxWidth: \"100%\", overflowX: \"auto\"/.test(an), \"view tabs strip\");\n});\nconst app = read(\"App.jsx\");\ntc(\"TC-PHONE-0003\", \"The phone's bell sits at the top of the page and no longer covers cards while scrolling\", () => {\n  const m = app.match(/function MobileNotificationBell\\(\\) \\{[\\s\\S]*?\\n\\}/);\n  ok(m, \"MobileNotificationBell not found\");\n  ok(m[0].includes('position: \"absolute\"') && !m[0].includes('position: \"fixed\"'), \"bell is still fixed\");\n});\nconsole.log(`\\n${pass} passed, ${fail} failed`);\nprocess.exit(fail ? 1 : 0);\n"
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
