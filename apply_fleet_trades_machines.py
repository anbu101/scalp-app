#!/usr/bin/env python3
"""FLEET_TRADES_MACHINES_20261215 — TD-241: Fleet Monitor Trades, pick the machines (several at once).

The Machine drop-down becomes a tick box per machine, as on Day summary: one or several (none ticked = every
machine). The list, its totals and Download CSV cover only the ticked machines. ?device=KEY, repeated; an old link
with one ?device= works as before. Day summary uses the same tick-box helper.
Tests monitor_server/test_monitor_server.py (TC-MONSRV-0136). Fleet Monitor only: live with its next deploy.
Usage: python3 apply_fleet_trades_machines.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'FLEET_TRADES_MACHINES_20261215'
PARENT = 'FLEET_DAY_MACHINES_20261215'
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
 "monitor_server/store.py": [
  [
   "def legs(day_from: str, day_to: str, device_key: Optional[str], strategy_id: Optional[str],\n         limit: int = 2000) -> List[Dict[str, Any]]:\n    sql = f\"SELECT * FROM legs WHERE ((day>=? AND day<=?) OR is_open=1) AND {IN_FLEET}\"   # ── FLEET_MEMBERSHIP_20261127 ──\n    args: list = [day_from, day_to]\n    if device_key:\n        sql += \" AND device_key=?\"\n",
   "def legs(day_from: str, day_to: str, device_key: Any, strategy_id: Optional[str],\n         limit: int = 2000) -> List[Dict[str, Any]]:\n    sql = f\"SELECT * FROM legs WHERE ((day>=? AND day<=?) OR is_open=1) AND {IN_FLEET}\"   # ── FLEET_MEMBERSHIP_20261127 ──\n    args: list = [day_from, day_to]\n    if isinstance(device_key, (list, tuple)):   # ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) several machines; empty = all\n        keys = [str(k) for k in device_key if k][:50]\n        if keys:\n            sql += f\" AND device_key IN ({','.join('?' * len(keys))})\"\n            args.extend(keys)\n    elif device_key:\n        sql += \" AND device_key=?\"\n",
   1
  ]
 ],
 "monitor_server/server.py": [
  [
   "    return {\"device\": q.get(\"device\", \"\")[:64], \"strategy\": q.get(\"strategy\", \"\").strip().upper()[:40],\n            \"from\": d_from, \"to\": d_to}\n",
   "    # ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) ?device=KEY, repeated: one or several machines (none = all)\n    devices = [k for k in dict.fromkeys(x[:64] for x in q.getlist(\"device\")) if k][:50]\n    return {\"device\": devices, \"strategy\": q.get(\"strategy\", \"\").strip().upper()[:40],\n            \"from\": d_from, \"to\": d_to}\n",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "# ── DEBUG_LINK_20261215 ── (TD-238) under an alert: the likely cause and fix (as on Telegram) and, for admins, \"Debug with Claude\"\n",
   "# ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) a tick box per machine, one or several (none ticked = all): Day summary and Trades\ndef _device_ticks(devs, picked) -> str:\n    return \"\".join(f'<label class=\"chk\"><input type=\"checkbox\" name=\"device\" value=\"{e(d[\"key\"])}\"'\n                   f'{\" checked\" if d[\"key\"] in picked else \"\"}> {e(d[\"label\"])}</label>' for d in devs)\n\n\n# ── DEBUG_LINK_20261215 ── (TD-238) under an alert: the likely cause and fix (as on Telegram) and, for admins, \"Debug with Claude\"\n",
   1
  ],
  [
   "    filt = (f'<form class=\"filters\" method=\"get\">{_device_select(devs, f[\"device\"])}'\n",
   "    filt = (f'<form class=\"filters\" method=\"get\">{_device_ticks(devs, f[\"device\"])}'   # ── FLEET_TRADES_MACHINES_20261215 ──\n",
   1
  ],
  [
   "            f'<a href=\"/trades.csv?{urlencode(f)}\">⬇ Download CSV</a></form>')\n",
   "            f'<a href=\"/trades.csv?{urlencode(f, doseq=True)}\">⬇ Download CSV</a></form>')   # ── FLEET_TRADES_MACHINES_20261215 ── every ticked machine\n",
   1
  ],
  [
   "    boxes = \"\".join(f'<label class=\"chk\"><input type=\"checkbox\" name=\"device\" value=\"{e(d[\"key\"])}\"'\n                    f'{\" checked\" if d[\"key\"] in picked else \"\"}> {e(d[\"label\"])}</label>' for d in devs)\n",
   "    boxes = _device_ticks(devs, picked)   # ── FLEET_TRADES_MACHINES_20261215 ──\n",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "\n\nuv.should_exit = True\n",
   "\n\n# ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) Trades: pick machines (several), none ticked = all; the CSV follows the ticks\nwith store.conn() as c:\n    c.execute(\"INSERT OR REPLACE INTO devices (key, label, tier, first_seen, last_seen, epoch, relay, membership) \"\n              \"VALUES ('ORD2', 'Order Two', 'STANDARD', ?, ?, 'E', 0, 'in')\", (time.time(), time.time()))\nstore.store_snapshot(\"ORD2\", {\"day\": store.ist_day(E0), \"totals\": {}, \"rows\": [], \"legs\": [\n    {\"id\": \"M1\", \"strategy_id\": \"IC_V4\", \"symbol\": \"Z9\", \"entry_ts\": E0 + 700, \"exit_ts\": E0 + 800, \"net\": 7}]}, time.time())\nq136 = f\"from={store.ist_day(E0)}&to={store.ist_day(E0)}\"\nt1 = admin.get(f\"/trades?device=ORD2&{q136}\").text\nt2 = admin.get(f\"/trades?device=ORD&device=ORD2&{q136}\").text\nt3 = admin.get(f\"/trades?{q136}\").text\nc2 = admin.get(f\"/trades.csv?device=ORD&device=ORD2&{q136}\").text\nc1 = admin.get(f\"/trades.csv?device=ORD2&{q136}\").text\ncheck(\"TC-MONSRV-0136 Trades machine filter: a tick box per machine; one ticked shows only its legs; two ticked show \"\n      \"both, newest entry first; none ticked shows every machine; the ticks stay ticked and Download CSV carries \"\n      \"every ticked machine; the CSV follows the same machines\",\n      \">Z9<\" in t1 and \">B2<\" not in t1 and 'value=\"ORD2\" checked' in t1 and 'value=\"ORD\" checked' not in t1\n      and 'type=\"checkbox\" name=\"device\" value=\"ORD\"' in t1 and \"<select name=\\\"device\\\">\" not in t1\n      and t2.find(\">Z9<\") < t2.find(\">B2<\") and t2.find(\">Z9<\") > 0 and \">D1<\" in t2\n      and 'value=\"ORD\" checked' in t2 and 'value=\"ORD2\" checked' in t2 and \"device=ORD&device=ORD2\" in t2\n      and \">Z9<\" in t3 and \">B2<\" in t3 and 'checked' not in t3[t3.find('<form class=\"filters\"'):t3.find(\">Show<\")]\n      and \",Z9,\" in c2 and \",B2,\" in c2 and \",Z9,\" in c1 and \",B2,\" not in c1,\n      (t2[-1500:], c2[:500]))\n\n\nuv.should_exit = True\n",
   1
  ],
  [
   "#                                        ── FLEET_DAY_MACHINES_20261215 ── (TD-240) TC-MONSRV-0135\n",
   "#                                        ── FLEET_DAY_MACHINES_20261215 ── (TD-240) TC-MONSRV-0135\n#                                        ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) TC-MONSRV-0136\n",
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
