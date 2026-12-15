#!/usr/bin/env python3
"""FLEET_DAY_MACHINES_20261215 — TD-240: Fleet Monitor Day summary, pick the machines.

A tick box per machine beside From / To; tick one or several (none ticked = every machine). The totals, the
machine cards and the By day table cover only the ticked machines; a single day works the same; the quick picks
(Today, This week, This month, Last 30 days) keep the ticks. ?device=KEY, repeated; an unknown key is ignored.
Tests monitor_server/test_monitor_server.py (TC-MONSRV-0135). Fleet Monitor only: live with its next deploy.
Usage: python3 apply_fleet_day_machines.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'FLEET_DAY_MACHINES_20261215'
PARENT = 'FLEET_DAY_RANGE_20261215'
PARENT_FILE = 'monitor_server/pages.py'
TESTS = [
 [
  ".",
  [
   "python3",
   "monitor_server/test_monitor_server.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "monitor_server/server.py": [
  [
   "    if d_from != d_to:\n        return pages.day_range_page(u, store.devices(), store.day_summaries_between(d_from, d_to),\n                                    store.event_counts(d_from, d_to), d_from, d_to, badge=_badge(),\n                                    partial=_partial(request), live=d_to == today)\n    day = d_from\n    return pages.day_page(u, store.devices(), store.day_summaries(day), store.event_counts(day), day,\n                          badge=_badge(), partial=_partial(request), live=day == today)\n",
   "    # ── FLEET_DAY_MACHINES_20261215 ── (TD-240) ?device=KEY, repeated: only those machines (none ticked = all)\n    devs = store.devices()\n    known = {d[\"key\"] for d in devs}\n    pick = [k for k in dict.fromkeys(x[:64] for x in q.getlist(\"device\")) if k in known]\n\n    def only(rows):\n        return [r for r in rows if r[\"device_key\"] in pick] if pick else rows\n\n    def only_c(c):\n        return {k: v for k, v in c.items() if k in pick} if pick else c\n    if d_from != d_to:\n        return pages.day_range_page(u, devs, only(store.day_summaries_between(d_from, d_to)),\n                                    only_c(store.event_counts(d_from, d_to)), d_from, d_to, badge=_badge(),\n                                    partial=_partial(request), live=d_to == today, picked=pick)\n    day = d_from\n    return pages.day_page(u, devs, only(store.day_summaries(day)), only_c(store.event_counts(day)), day,\n                          badge=_badge(), partial=_partial(request), live=day == today, picked=pick)\n",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "def day_page(user, devs, sums, counts, day, badge: int = 0, partial: bool = False, live: bool = False) -> str:\n",
   "def day_page(user, devs, sums, counts, day, badge: int = 0, partial: bool = False, live: bool = False,\n             picked=()) -> str:   # ── FLEET_DAY_MACHINES_20261215 ── picked: the machines ticked (none = all)\n",
   1
  ],
  [
   "    filt = _day_filters(day, day)   # ── FLEET_DAY_RANGE_20261215 ── From / To: pick a period\n",
   "    filt = _day_filters(day, day, devs, picked)   # ── FLEET_DAY_RANGE_20261215 ── From / To  ── FLEET_DAY_MACHINES_20261215 ── machines\n",
   1
  ],
  [
   "def _day_filters(d_from: str, d_to: str) -> str:\n    \"\"\"From / To and quick picks (today, this week from Monday, this month, last 30 days).\"\"\"\n",
   "def _day_filters(d_from: str, d_to: str, devs=(), picked=()) -> str:\n    \"\"\"From / To, a tick box per machine (none ticked = all; several may be) and quick picks (today, this week\n    from Monday, this month, last 30 days) that keep the ticks. ── FLEET_DAY_MACHINES_20261215 ── (TD-240) machines\"\"\"\n",
   1
  ],
  [
   "    links = \"\".join(f'<a href=\"/day?{urlencode({\"from\": a.strftime(\"%Y-%m-%d\"), \"to\": b.strftime(\"%Y-%m-%d\")})}\">{n}</a>'\n                       for n, a, b in picks)\n    return (f'<form class=\"filters\" method=\"get\"><label>From<input type=\"date\" name=\"from\" value=\"{e(d_from)}\"></label>'\n            f'<label>To<input type=\"date\" name=\"to\" value=\"{e(d_to)}\"></label>'\n            f'<button class=\"p\">Show</button>{links}</form>')\n",
   "    keep = [(\"device\", k) for k in picked]\n    links = \"\".join(f'<a href=\"/day?{urlencode([(\"from\", a.strftime(\"%Y-%m-%d\")), (\"to\", b.strftime(\"%Y-%m-%d\"))] + keep)}\">{n}</a>'\n                    for n, a, b in picks)\n    boxes = \"\".join(f'<label class=\"chk\"><input type=\"checkbox\" name=\"device\" value=\"{e(d[\"key\"])}\"'\n                    f'{\" checked\" if d[\"key\"] in picked else \"\"}> {e(d[\"label\"])}</label>' for d in devs)\n    return (f'<form class=\"filters\" method=\"get\"><label>From<input type=\"date\" name=\"from\" value=\"{e(d_from)}\"></label>'\n            f'<label>To<input type=\"date\" name=\"to\" value=\"{e(d_to)}\"></label>{boxes}'\n            f'<button class=\"p\">Show</button>{links}</form>')\n",
   1
  ],
  [
   "def day_range_page(user, devs, sums, counts, d_from, d_to, badge: int = 0, partial: bool = False,\n                   live: bool = False) -> str:\n",
   "def day_range_page(user, devs, sums, counts, d_from, d_to, badge: int = 0, partial: bool = False,\n                   live: bool = False, picked=()) -> str:   # ── FLEET_DAY_MACHINES_20261215 ──\n",
   1
  ],
  [
   "    body = ('<h1>Day summary</h1>' + _day_filters(d_from, d_to)\n",
   "    body = ('<h1>Day summary</h1>' + _day_filters(d_from, d_to, devs, picked)   # ── FLEET_DAY_MACHINES_20261215 ──\n",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "\n\nuv.should_exit = True\n",
   "\n\n# ── FLEET_DAY_MACHINES_20261215 ── (TD-240) Day summary: pick machines (several), none ticked = all\nm1 = admin.get(\"/day?from=2026-10-05&to=2026-10-08&device=RGB\")\nm2 = admin.get(\"/day?from=2026-10-05&to=2026-10-08&device=RGA&device=RGB\")\nm3 = admin.get(\"/day?day=2026-10-06&device=RGA\")\nm4 = admin.get(\"/day?from=2026-10-05&to=2026-10-08&device=NOPE\")\ncheck(\"TC-MONSRV-0135 Day summary machine filter: a tick box per machine; one ticked shows only that machine's card and \"\n      \"totals; several ticked add up those; works for one day too; the ticks stay ticked and the quick picks keep them; \"\n      \"an unknown machine is ignored (all shown)\",\n      m1.status_code == 200 and \"<h3>Range B</h3>\" in m1.text and \"<h3>Range A</h3>\" not in m1.text\n      and \"+₹2,000\" in m1.text and \"+₹2,900\" not in m1.text and 'value=\"RGB\" checked' in m1.text\n      and 'value=\"RGA\" checked' not in m1.text and 'type=\"checkbox\" name=\"device\" value=\"RGA\"' in m1.text\n      and \"device=RGB\" in m1.text[m1.text.find(\">Show<\"):m1.text.find(\"</form>\", m1.text.find(\">Show<\"))]\n      and \"<h3>Range A</h3>\" in m2.text and \"<h3>Range B</h3>\" in m2.text and \"+₹2,900\" in m2.text\n      and 'value=\"RGA\" checked' in m2.text and 'value=\"RGB\" checked' in m2.text\n      and m3.status_code == 200 and \"<h3>Range A</h3>\" in m3.text and \"<h3>Range B</h3>\" not in m3.text\n      and \"Open P&amp;L (not booked)\" in m3.text and 'value=\"RGA\" checked' in m3.text\n      and m4.status_code == 200 and \"+₹2,900\" in m4.text,\n      (m1.text[-2500:], m3.text[:300]))\n\n\nuv.should_exit = True\n",
   1
  ],
  [
   "#                                        ── FLEET_DAY_RANGE_20261215 ── (TD-239, DEF-180) TC-MONSRV-0133…0134\n",
   "#                                        ── FLEET_DAY_RANGE_20261215 ── (TD-239, DEF-180) TC-MONSRV-0133…0134\n#                                        ── FLEET_DAY_MACHINES_20261215 ── (TD-240) TC-MONSRV-0135\n",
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
