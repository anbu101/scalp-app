#!/usr/bin/env python3
"""SUPPORT_SAVE_ERR_20261215 — Fleet Monitor Support Settings: a refused Save (LIVE without the confirm box, nothing changed,
a bad value) came back on the FIRST strategy in the rail instead of the one being saved, and on the address /support/save,
where the live refresh GETs 405 and the header says "Reconnecting…" (DEF-173, seen by Anbu switching Ionic to LIVE on the VPS).
Now the error page keeps the saved strategy picked, and every Support page names its real address (#pgurl); app.js puts it
in the address bar and refreshes from it. Test: TC-MONSRV-0130 (also proves a Save with the confirm box ticked goes out
as a confirmed LIVE set). Usage: python3 apply_support_save_err.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'SUPPORT_SAVE_ERR_20261215'
PARENT = 'SUPPORT_ONE2ONE_20261215'
PARENT_FILE = 'monitor_server/pages.py'
TESTS = [
 [
  "monitor_server",
  [
   "python3",
   "test_monitor_server.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "monitor_server/server.py": [
  [
   "                  auto: bool = True):",
   "                  auto: bool = True, pick: str = \"\"):   # ── SUPPORT_SAVE_ERR_20261215: pick = the strategy a refused Save was on ──",
   1
  ],
  [
   "pick=(request.query_params.get(\"s\") or \"\").strip().upper() or None)   # ── SUPPORT_RAIL_20261215 ──",
   "pick=pick or (request.query_params.get(\"s\") or \"\").strip().upper() or None)   # ── SUPPORT_RAIL_20261215 / SUPPORT_SAVE_ERR_20261215 ──",
   1
  ],
  [
   "error=\"Read the settings first (Read again), then save.\", status=400, auto=False)",
   "error=\"Read the settings first (Read again), then save.\", status=400, auto=False, pick=sid)",
   1
  ],
  [
   "error=\"; \".join(errors)[:600], status=400, auto=False)",
   "error=\"; \".join(errors)[:600], status=400, auto=False, pick=sid)",
   1
  ],
  [
   "error=\"Nothing changed.\", status=400, auto=False)",
   "error=\"Nothing changed.\", status=400, auto=False, pick=sid)",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "    notes = \"\"\n    if not on:",
   "    # ── SUPPORT_SAVE_ERR_20261215 (DEF-173): the page's real address — a refused POST renders this page at /support/save or\n    # /support/ask; app.js puts this address in the address bar and refreshes from it, so the live refresh keeps working.\n    purl = f\"/machine/{key}/support?tab={tab}\" + (f\"&s={pick}\" if tab == \"settings\" and pick else \"\")\n    head += f'<span id=\"pgurl\" data-url=\"{e(purl)}\" hidden></span>'\n    notes = \"\"\n    if not on:",
   1
  ],
  [
   "function tails(){",
   "function purl(){var p=m.querySelector('#pgurl');return p?p.getAttribute('data-url'):location.href;}/* SUPPORT_SAVE_ERR_20261215 */\nfunction tails(){",
   1
  ],
  [
   "fetch(location.href,{headers:{'X-Partial':'1'},credentials:'same-origin',cache:'no-store'})",
   "fetch(purl(),{headers:{'X-Partial':'1'},credentials:'same-origin',cache:'no-store'})",
   1
  ],
  [
   "if(m){tails();conds();",
   "if(m){var pu=purl();if(pu!==location.pathname+location.search)history.replaceState(null,'',pu);tails();conds();",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "\n\nuv.should_exit = True\n",
   "\n# ── SUPPORT_SAVE_ERR_20261215 (DEF-173): a refused Save stays on the strategy that was being saved, on a page address that lives ──\nsv130 = admin.post(\"/machine/KEY-RAVI/support/save\", data={\"csrf\": sup_csrf, \"strategy\": \"IC_V4\", \"f.trade_execution_mode\": \"LIVE\", \"t.trade_execution_mode\": \"str\"})\njs130 = admin.get(re.search(r'src=\"(/static/app\\.js[^\"]*)\"', sv130.text).group(1)).text\nsv130b = admin.post(\"/machine/KEY-RAVI/support/save\", data={\"csrf\": sup_csrf, \"strategy\": \"IC_V4\", \"f.trade_execution_mode\": \"LIVE\", \"t.trade_execution_mode\": \"str\", \"confirm\": \"1\"})\npend130 = [q for q in (ingest2(\"KEY-RAVI\", \"HW-RAVI\").json().get(\"support\") or []) if q[\"kind\"] == \"set\" and q[\"args\"].get(\"strategy\") == \"IC_V4\"]\ncheck(\"TC-MONSRV-0130 a Save the portal refuses (LIVE without the confirm box) comes back with the reason on the SAME strategy \"\n      \"(Ionic stays picked in the rail and shown), and the page names its real address (#pgurl) so app.js puts it in the \"\n      \"address bar and refreshes from it instead of GETting /support/save (no 'Reconnecting…'); the same Save with the \"\n      \"confirm box ticked goes to the machine as a confirmed LIVE set\",\n      sv130.status_code == 400 and \"confirmation box\" in sv130.text and 'name=\"strategy\" value=\"IC_V4\"' in sv130.text\n      and 'class=\"sr on\" data-sid=\"IC_V4\"' in sv130.text and 'id=\"pgurl\" data-url=\"/machine/KEY-RAVI/support?tab=settings&amp;s=IC_V4\"' in sv130.text\n      and \"function purl()\" in js130 and \"history.replaceState(null,'',pu)\" in js130 and \"fetch(purl(),\" in js130\n      and sv130b.status_code == 303 and [(q[\"args\"][\"strategy\"], q[\"args\"][\"value\"], q[\"args\"][\"confirm\"]) for q in pend130] == [(\"IC_V4\", \"LIVE\", True)],\n      (sv130.status_code, [(q[\"args\"]) for q in pend130]))\nfor q in pend130:\n    ingest2(\"KEY-RAVI\", \"HW-RAVI\", support_results=[{\"id\": q[\"id\"], \"ok\": True, \"data\": {\"setting\": \"IC_V4.trade_execution_mode\", \"before\": \"PAPER\", \"after\": \"LIVE\"}}])\n\n\nuv.should_exit = True\n",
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
