#!/usr/bin/env python3
"""SETTINGS_FRESH_20261216 — DEF-187: Support → Settings showed a machine's settings from the day before.

The portal re-read a machine's settings only when it had no answer or a change was made through the portal — never
for a change made in the app. On 16 Dec Dhivakar's VPS ran VET and TMA2 LIVE (switched in the app at 08:51–08:53)
while the tab still showed PAPER from the 15 Dec 12:39 answer ("as of 12:39:26 IST · v12.0.72", no date).
monitor_server/server.py: the machine is asked again when the tab is opened (not on the page's live refresh) and
the answer is over 5 minutes old, and when the machine's report, newer than the answer, shows a strategy in another
mode. monitor_server/pages.py: 'as of <day> <time>' when the answer is not from today.
Redeploy the Fleet Monitor (no app release). Tests TC-MONSRV-0144..0146.
Run: python3 apply_settings_fresh.py   ·   --rollback undoes."""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'SETTINGS_FRESH_20261216'
PARENT = 'REMOTE_UPDATE_20261216'
PARENT_FILE = 'monitor_server/server.py'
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
   "from datetime import datetime, timedelta   # ── SUPPORT_UX_20261215 ──\nfrom typing import Optional\n\n",
   "from datetime import datetime, timedelta   # ── SUPPORT_UX_20261215 ──\nfrom typing import List, Optional   # ── SETTINGS_FRESH_20261216 ── List\n\n",
   1
  ],
  [
   "\ndef _settings_auto_ask(u: dict, d: dict, now: float, ask: bool = True):\n    \"\"\"── SUPPORT_UX3 / SUPPORT_MIRROR_20261215 ── (the settings answer to show, the changes since it, a fresh read on\n    its way?). The machine is asked only when there is no answer at all, the last one expired a while ago, or a change\n    landed after it — never on a timer; Read again asks any time.\"\"\"\n    rows = [r for r in support.listing(d[\"key\"], [\"settings\"], limit=8) if not (r.get(\"args\") or {}).get(\"strategy\")]\n    pending = next((r for r in rows if r[\"status\"] == \"pending\"), None)\n    done = next((r for r in rows if r[\"status\"] == \"done\"), None)\n    since = float(done.get(\"result_at\") or 0) if done else 0.0\n    sets = [r for r in support.listing(d[\"key\"], [\"set\"], limit=12)\n            if r[\"status\"] == \"pending\" or float(r.get(\"created\") or 0) > since or (not done and now - float(r.get(\"created\") or 0) < 600)]\n    stale = done is None or any(r[\"status\"] == \"done\" and float(r.get(\"result_at\") or 0) > since for r in sets)\n    expired_lately = bool(rows and rows[0][\"status\"] == \"expired\" and now - float(rows[0].get(\"created\") or 0) < 1200)\n",
   "\nSETTINGS_OPEN_MAX_AGE_S = 300   # ── SETTINGS_FRESH_20261216 ── opening the tab re-reads an answer older than this\n\n\ndef _norm_mode(v) -> str:\n    return str(v or \"\").strip().upper().replace(\"+\", \"_\").replace(\" \", \"_\")\n\n\ndef _mode_drift(done: Optional[dict], snap: Optional[dict]) -> List[str]:\n    \"\"\"── SETTINGS_FRESH_20261216 ── (DEF-187) strategies whose mode in the machine's report (newer than the settings answer) differs\n    from the answer: a change made in the app itself, which the portal never hears of otherwise.\"\"\"\n    if not done or not isinstance(snap, dict) or float(snap.get(\"ts\") or 0) <= float(done.get(\"result_at\") or 0):\n        return []\n    data = ((done.get(\"result\") or {}).get(\"data\") or {})\n    strats = data.get(\"strategies\") if isinstance(data.get(\"strategies\"), dict) else {}\n    key = data.get(\"mode_key\") or \"trade_execution_mode\"\n    out = []\n    for r in ((snap.get(\"data\") or {}).get(\"rows\") or []):\n        sid, m = str(r.get(\"id\") or \"\"), _norm_mode(r.get(\"mode\"))\n        cfg = strats.get(sid)\n        if m and isinstance(cfg, dict) and _norm_mode(cfg.get(key)) and _norm_mode(cfg.get(key)) != m:\n            out.append(sid)\n    return out\n\n\ndef _settings_auto_ask(u: dict, d: dict, now: float, ask: bool = True, snap: Optional[dict] = None, opened: bool = False):\n    \"\"\"── SUPPORT_UX3 / SUPPORT_MIRROR_20261215 ── (the settings answer to show, the changes since it, a fresh read on\n    its way?). The machine is asked only when there is no answer at all, the last one expired a while ago, or a change\n    landed after it — never on a timer; Read again asks any time.\n    ── SETTINGS_FRESH_20261216 ── (DEF-187) also when the tab is opened (not a live refresh) and the answer is over 5 min old, and when\n    the machine's report shows a strategy mode the answer does not (changed in the app: VET / TMA2 set LIVE there).\"\"\"\n    rows = [r for r in support.listing(d[\"key\"], [\"settings\"], limit=8) if not (r.get(\"args\") or {}).get(\"strategy\")]\n    pending = next((r for r in rows if r[\"status\"] == \"pending\"), None)\n    done = next((r for r in rows if r[\"status\"] == \"done\"), None)\n    since = float(done.get(\"result_at\") or 0) if done else 0.0\n    sets = [r for r in support.listing(d[\"key\"], [\"set\"], limit=12)\n            if r[\"status\"] == \"pending\" or float(r.get(\"created\") or 0) > since or (not done and now - float(r.get(\"created\") or 0) < 600)]\n    stale = done is None or any(r[\"status\"] == \"done\" and float(r.get(\"result_at\") or 0) > since for r in sets)\n    stale = stale or (opened and now - since > SETTINGS_OPEN_MAX_AGE_S) or bool(_mode_drift(done, snap))   # ── SETTINGS_FRESH_20261216 ──\n    expired_lately = bool(rows and rows[0][\"status\"] == \"expired\" and now - float(rows[0].get(\"created\") or 0) < 1200)\n",
   1
  ],
  [
   "    if tab == \"settings\":\n        sreq, setres, refreshing = _settings_auto_ask(u, d, now, ask=auto)   # ── SUPPORT_UX3_20261215 ──\n    html = pages.support_page(u, d, tab, reqs, audit_rows, tokens, strategies, now, badge=_badge(now),\n",
   "    if tab == \"settings\":\n        sreq, setres, refreshing = _settings_auto_ask(u, d, now, ask=auto, snap=store.snapshots().get(d[\"key\"]),\n                                                      opened=not _partial(request))   # ── SUPPORT_UX3_20261215 / SETTINGS_FRESH_20261216 ──\n    html = pages.support_page(u, d, tab, reqs, audit_rows, tokens, strategies, now, badge=_badge(now),\n",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "        return datetime.fromtimestamp(float(ts), IST).strftime(\"%H:%M\")\n    except Exception:\n        return \"—\"\n\n\ndef dt(ts: Any) -> str:\n",
   "        return datetime.fromtimestamp(float(ts), IST).strftime(\"%H:%M\")\n    except Exception:\n        return \"—\"\n\n\ndef day_of(ts: Any) -> str:\n    \"\"\"── SETTINGS_FRESH_20261216 ── the IST day of a timestamp ('' when unreadable).\"\"\"\n    try:\n        return datetime.fromtimestamp(float(ts), IST).strftime(\"%Y-%m-%d\")\n    except Exception:\n        return \"\"\n\n\ndef dt(ts: Any) -> str:\n",
   1
  ],
  [
   "    allowed = ent.get(\"strategies\") if isinstance(ent.get(\"strategies\"), list) else None   # no list → everything, as the app does\n    asof = f'as of {hms(sreq.get(\"result_at\"))} IST · v{e(d.get(\"version\") or \"?\")} · {e(d.get(\"ui_level\") or \"\")} user'\n    trade_on = gc.get(\"trade_on\")\n",
   "    allowed = ent.get(\"strategies\") if isinstance(ent.get(\"strategies\"), list) else None   # no list → everything, as the app does\n    # ── SETTINGS_FRESH_20261216 ── (DEF-187) the date too when the answer is not from today\n    _when = (hms(sreq.get(\"result_at\")) if day_of(sreq.get(\"result_at\")) == day_of(now)\n             else dt(sreq.get(\"result_at\")))\n    asof = f'as of {_when} IST · v{e(d.get(\"version\") or \"?\")} · {e(d.get(\"ui_level\") or \"\")} user'\n    trade_on = gc.get(\"trade_on\")\n",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "\nuv.should_exit = True\n",
   "\n# ── SETTINGS_FRESH_20261216 (DEF-187) the Settings tab re-reads a stale answer: on open after 5 min, and when the\n# machine's report shows a mode the answer does not (VET / TMA2 set LIVE in the app); the date when not today ──\ndef _sf_reset(result_age, mode=\"PAPER\"):\n    with store.conn() as c:\n        c.execute(\"DELETE FROM support_requests WHERE device_key='KEY-RAVI' AND kind IN ('settings', 'set')\")\n    row = SUP.create(\"KEY-RAVI\", \"settings\", {}, \"anbu\")\n    SUP.store_results(\"KEY-RAVI\", [{\"id\": row[\"id\"], \"ok\": True, \"kind\": \"settings\", \"ts\": time.time(),\n                                    \"data\": {\"version\": \"12.0.76\", \"ui_level\": \"admin\", \"global_config\": {\"trade_on\": True},\n                                             \"mode_key\": \"trade_execution_mode\",\n                                             \"strategies\": {\"VET_V1\": {\"trade_execution_mode\": mode}}}}])\n    with store.conn() as c:\n        c.execute(\"UPDATE support_requests SET result_at=? WHERE id=?\", (time.time() - result_age, row[\"id\"]))\n    return row\n\n\ndef _sf_pending():\n    return [r for r in SUP.listing(\"KEY-RAVI\", [\"settings\"], limit=20) if r[\"status\"] == \"pending\"]\n\n\nSFP = {\"x-partial\": \"1\"}\nstore.store_snapshot(\"KEY-RAVI\", {\"rows\": [{\"id\": \"VET_V1\", \"mode\": \"PAPER\"}], \"totals\": {}, \"legs\": []}, time.time() - 3600)\n_sf_reset(60)\nadmin.get(\"/machine/KEY-RAVI/support?tab=settings\")\nfresh_open = len(_sf_pending())\n_sf_reset(600)\nadmin.get(\"/machine/KEY-RAVI/support?tab=settings\", headers=SFP)\nold_refresh = len(_sf_pending())\nadmin.get(\"/machine/KEY-RAVI/support?tab=settings\")\nold_open = len(_sf_pending())\ncheck(\"TC-MONSRV-0144 opening Support → Settings re-reads the machine when its answer is over 5 minutes old (not when \"\n      \"fresh, and not on the page's own live refresh)\",\n      fresh_open == 0 and old_refresh == 0 and old_open == 1, (fresh_open, old_refresh, old_open))\n\n_sf_reset(60)\nstore.store_snapshot(\"KEY-RAVI\", {\"rows\": [{\"id\": \"VET_V1\", \"mode\": \"LIVE\"}], \"totals\": {}, \"legs\": []}, time.time())\nadmin.get(\"/machine/KEY-RAVI/support?tab=settings\", headers=SFP)\ndrift = len(_sf_pending())\n_sf_reset(60, mode=\"LIVE\")\nstore.store_snapshot(\"KEY-RAVI\", {\"rows\": [{\"id\": \"VET_V1\", \"mode\": \"LIVE\"}], \"totals\": {}, \"legs\": []}, time.time())\nadmin.get(\"/machine/KEY-RAVI/support?tab=settings\", headers=SFP)\nsame = len(_sf_pending())\ncheck(\"TC-MONSRV-0145 when the machine's report (newer than the settings answer) shows a strategy in another mode — \"\n      \"VET_V1 LIVE, answer PAPER: set in the app — the machine is asked again, even on a live refresh; same mode: not\",\n      drift == 1 and same == 0 and server._mode_drift(None, None) == [], (drift, same))\n\nr146 = _sf_reset(86400 + 120)\npg146 = admin.get(\"/machine/KEY-RAVI/support?tab=settings\", headers=SFP).text\nra146 = SUP.get(r146[\"id\"])[\"result_at\"]\nr146b = _sf_reset(30)\npg146b = admin.get(\"/machine/KEY-RAVI/support?tab=settings\", headers=SFP).text\nrb146 = SUP.get(r146b[\"id\"])[\"result_at\"]\ncheck(\"TC-MONSRV-0146 the Settings answer says 'as of <day> <time> IST' when it is not from today, 'as of <time>' when it is\",\n      f\"as of {pages.dt(ra146)} IST\" in pg146 and f\"as of {pages.hms(rb146)} IST\" in pg146b\n      and f\"as of {pages.dt(rb146)}\" not in pg146b, (pages.dt(ra146), pages.hms(rb146)))\n\nuv.should_exit = True\n",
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
