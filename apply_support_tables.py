#!/usr/bin/env python3
"""SUPPORT_TABLES_GUARD_20261216 — DEF-186: the Fleet Monitor's Settings tab was stale for Tigris 2 Edition 1.1.

f1a524a4 changed frontend/src/pages/Settings.jsx without regenerating the portal's tables, so the Settings tab lacked
'Buy after the basket SL: from' (adj_sl_from) and showed the old ₹4,500 / ₹100 helper texts; TC-MONSRV-0115 / 0119
failed on main (the same miss as DEF-183). Regenerated monitor_server/support_labels.py and support_schema.py
(scripts/gen_support_labels.py, gen_support_schema.py). New checklist item CL-26: a change to Settings.jsx, the tables
or their generators runs both generators' --check.
Redeploy the Fleet Monitor (no app release).
Tests TC-GATE-0092..0094 (0038 / 0040 now 26 items), TC-MONSRV-0115 / 0119 pass again.
Run: python3 apply_support_tables.py   ·   --rollback undoes."""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'SUPPORT_TABLES_GUARD_20261216'
PARENT = 'DEPLOY_TAG_GUARD_20261216'
PARENT_FILE = 'scripts/checklist/items.py'
TESTS = [
 [
  ".",
  [
   "python3",
   "scripts/test_reliability_checklist.py"
  ]
 ],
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
 "scripts/checklist/items.py": [
  [
   "#                              ── DEPLOY_TAG_GUARD_20261216 ── CL-25 (DEF-185)\n#\n",
   "#                              ── DEPLOY_TAG_GUARD_20261216 ── CL-25 (DEF-185)\n#                              ── SUPPORT_TABLES_GUARD_20261216 ── CL-26 (DEF-186)\n#\n",
   1
  ],
  [
   "\nITEMS = [\n",
   "\n\n# ── CL-26 the portal's Settings tables follow the app's Settings page ── SUPPORT_TABLES_GUARD_20261216 ── (DEF-186)\nSUPPORT_GENERATORS = (\"scripts/gen_support_labels.py\", \"scripts/gen_support_schema.py\")\nSUPPORT_TRIGGERS = (\"frontend/src/pages/Settings.jsx\", \"monitor_server/support_labels.py\",\n                    \"monitor_server/support_schema.py\") + SUPPORT_GENERATORS\n\n\ndef cl26(ctx):\n    import os\n    import subprocess\n    import sys\n    if not any(f.path in SUPPORT_TRIGGERS for f in ctx.files):\n        return False, [], \"\"\n    out, ran = [], 0\n    for g in SUPPORT_GENERATORS:\n        if not os.path.isfile(g):\n            continue\n        ran += 1\n        try:\n            r = subprocess.run([sys.executable, g, \"--check\"], capture_output=True, text=True, timeout=120)\n        except Exception as e:\n            out.append(f\"{g} --check could not run: {e!r}\"[:300])\n            continue\n        if r.returncode != 0:\n            why = ((r.stdout + r.stderr).strip().splitlines() or [\"stale\"])[-1][:200]\n            out.append(f\"{why} — the Fleet Monitor's Settings tab draws the app's Settings page from this table; \"\n                       f\"run python3 {g} and commit the table with the Settings change (DEF-186: Tigris 2 Ed 1.1's \"\n                       f\"new field and helper texts never reached the portal)\")\n    return True, out, f\"{ran} support table(s) checked\"\n\nITEMS = [\n",
   1
  ],
  [
   "                   \"scalp-app release while that build ran)\"),\n]\n",
   "                   \"scalp-app release while that build ran)\"),\n    dict(id=\"CL-26\", kind=\"auto\", title=\"The portal's Settings tables follow the app's Settings page\", fn=cl26,\n         trigger=\"a change to frontend/src/pages/Settings.jsx, to monitor_server/support_labels.py / support_schema.py, \"\n                 \"or to their generators (scripts/gen_support_labels.py, gen_support_schema.py)\",\n         check=\"both generators' --check pass: the portal's Settings tab (labels and layout) matches the app's page\",\n         incidents=\"DEF-186 (16 Dec: Tigris 2 Edition 1.1 (f1a524a4) changed Settings.jsx without regenerating; the \"\n                   \"portal's Settings tab lacked 'Buy after the basket SL: from' and showed the old ₹4,500 helper \"\n                   \"texts, and TC-MONSRV-0115 / 0119 failed on main)\"),\n]\n",
   1
  ]
 ],
 "scripts/test_reliability_checklist.py": [
  [
   "rc, out = cli(\"--list\")\nchk(\"TC-GATE-0038\", \"--list shows 25 items, each with trigger, check and incidents\",\n    \"25 items\" in out and out.count(\"incidents:\") == 25 and out.count(\"trigger:\") == 25, out[:300])\ncommit(d, \"x\")\n",
   "rc, out = cli(\"--list\")\nchk(\"TC-GATE-0038\", \"--list shows 26 items, each with trigger, check and incidents\",\n    \"26 items\" in out and out.count(\"incidents:\") == 26 and out.count(\"trigger:\") == 26, out[:300])\ncommit(d, \"x\")\n",
   1
  ],
  [
   "\n# ── items.py itself ──────────────────────────────────────────────────\nns = {}\nexec(compile(open(ITEMS).read(), ITEMS, \"exec\"), ns)\nids = [i[\"id\"] for i in ns[\"ITEMS\"]]\nchk(\"TC-GATE-0040\", \"items: unique ids CL-01…CL-25, kind auto|ack, every item names its incidents\",\n    ids == [f\"CL-{n:02d}\" for n in range(1, 26)] and all(i[\"kind\"] in (\"auto\", \"ack\") and i[\"incidents\"]\n                                                         and i[\"trigger\"] and i[\"check\"] for i in ns[\"ITEMS\"]), ids)\n",
   "\n# ── SUPPORT_TABLES_GUARD_20261216 ── CL-26: the portal's Settings tables are regenerated with the Settings page (DEF-186) ──\nGEN = ('''import pathlib, sys\nsrc = pathlib.Path(\"frontend/src/pages/Settings.jsx\").read_text()\ntab = pathlib.Path(\"monitor_server/support_labels.py\")\nif \"--check\" in sys.argv:\n    if not tab.exists() or tab.read_text() != repr(src):\n        print(\"monitor_server/support_labels.py is stale - run python3 scripts/gen_support_labels.py\")\n        sys.exit(1)\n    sys.exit(0)\ntab.parent.mkdir(exist_ok=True)\ntab.write_text(repr(src))\n''')\nd = repo()\nput(d, \"frontend/src/pages/Settings.jsx\", \"<Field label=\\\"Lots\\\" />\\n\")\nput(d, \"scripts/gen_support_labels.py\", GEN)\nsubprocess.run([sys.executable, \"scripts/gen_support_labels.py\"], cwd=d)\ngit(d, \"add\", \"-A\")\ngit(d, \"commit\", \"-qm\", \"tables\")\nrc, out, fin = one(d, \"frontend/src/pages/Settings.jsx\", \"<Field label=\\\"Lots\\\" />\\n<Field label=\\\"Buy after\\\" />\\n\")\nchk(\"TC-GATE-0092\", \"CL-26: a Settings.jsx change without regenerating the portal's table fails and names the command (DEF-186)\",\n    status_of(fin, \"CL-26\") == \"fail\" and \"python3 scripts/gen_support_labels.py\" in out, (fin, out[-500:]))\nsubprocess.run([sys.executable, \"scripts/gen_support_labels.py\"], cwd=d)\ngit(d, \"add\", \"-A\")\nrc, out, fin = commit(d)\nchk(\"TC-GATE-0093\", \"CL-26: the same change with the table regenerated passes\", status_of(fin, \"CL-26\") == \"pass\", (fin, out[-500:]))\nrc, out, fin = one(d, \"backend/app/engine/ic/ic_engine.py\", \"x = 2\\n\")\nchk(\"TC-GATE-0094\", \"CL-26: a change that touches neither the Settings page nor its tables does not trigger it\",\n    status_of(fin, \"CL-26\") is None, fin)\nshutil.rmtree(d, ignore_errors=True)\n\n# ── items.py itself ──────────────────────────────────────────────────\nns = {}\nexec(compile(open(ITEMS).read(), ITEMS, \"exec\"), ns)\nids = [i[\"id\"] for i in ns[\"ITEMS\"]]\nchk(\"TC-GATE-0040\", \"items: unique ids CL-01…CL-26, kind auto|ack, every item names its incidents\",\n    ids == [f\"CL-{n:02d}\" for n in range(1, 27)] and all(i[\"kind\"] in (\"auto\", \"ack\") and i[\"incidents\"]\n                                                         and i[\"trigger\"] and i[\"check\"] for i in ns[\"ITEMS\"]), ids)\n",
   1
  ]
 ],
 "monitor_server/support_labels.py": [
  [
   "        \"adj_after_iv_sl\": \"Buy after\",\n        \"adj_trail_arm_pct\": \"Buy trail: arms at + %\",\n",
   "        \"adj_after_iv_sl\": \"Buy after\",\n        \"adj_sl_from\": \"Buy after the basket SL: from\",\n        \"adj_trail_arm_pct\": \"Buy trail: arms at + %\",\n",
   1
  ]
 ],
 "monitor_server/support_schema.py": [
  [
   "                        'label': 'Profit bank ₹ per lot',\n                        'helper': \"When day MTM rises this × the day's lots above the last bank (₹4,500 × 10 lots = ₹45,000), \"\n                                  'the open shorts are bought back — their wings stay — and re-sold the next minute at the '\n",
   "                        'label': 'Profit bank ₹ per lot',\n                        'helper': \"When day MTM rises this × the day's lots above the last bank (₹3,500 × 10 lots = ₹35,000), \"\n                                  'the open shorts are bought back — their wings stay — and re-sold the next minute at the '\n",
   1
  ],
  [
   "                       {'kind': 'field',\n                        'label': 'Buy trail: arms at + %',\n                        'helper': \"The buy's trailing exit arms once a 1m close is this % above its entry (75 → ₹100 buy arms at \"\n                                  '₹175). 0 = no trail (exits with the basket / at the exit time).',\n                        'ctls': [{'ctl': 'number', 'min': 0, 'path': 'adj_trail_arm_pct', 'default': 75}]},\n",
   "                       {'kind': 'field',\n                        'label': 'Buy after the basket SL: from',\n                        'helper': 'The buy after the basket SL is placed only when its minute is at or after this time (IST). An '\n                                  'earlier SL ends the day as in TSG V1: a call bought late has little time left to lose its '\n                                  'premium. Blank = any time. Edition 1.1: 14:00.',\n                        'ctls': [{'ctl': 'text', 'path': 'adj_sl_from', 'default': ''}]},\n                       {'kind': 'field',\n                        'label': 'Buy trail: arms at + %',\n                        'helper': \"The buy's trailing exit arms once a 1m close is this % above its entry (75 → ₹110 buy arms at \"\n                                  '₹192.50). 0 = no trail (exits with the basket / at the exit time).',\n                        'ctls': [{'ctl': 'number', 'min': 0, 'path': 'adj_trail_arm_pct', 'default': 75}]},\n",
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
if all(FENCE in read(rel) or (EDITS.get(rel) and all(e[1] in read(rel) for e in EDITS[rel])) for rel in TARGETS) \
        and all(os.path.exists(rp(rel)) for rel in NEW_FILES):   # generated tables carry no fence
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
