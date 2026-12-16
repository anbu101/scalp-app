#!/usr/bin/env python3
"""TRADE_SIDE_20261216 — TD-253: single-leg lines in the Market Makers channel say BUY or SELL.

A single-leg trade (an IC adjustment, a TMA2 sold leg) showed '25450PE @ 82.35' without its direction: the app sent the
leg's name ('L2A') as side. App: backend/app/monitor/tap.py ships action BUY / SELL (from action, trade_direction
LONG / SHORT, or a BUY / SELL side); IC adjustments say action (BUY). Portal: monitor_server/trade_relay.py writes
'BUY 25450PE @ 82.35'; an older app that sends neither shows no word.
Release the app (machines) and redeploy the Fleet Monitor.
Tests backend/app/monitor/test_monitor_ship.py (TC-MON-0037), monitor_server/test_trade_relay.py (TC-FLTRD-0011).
Run: python3 apply_trade_side.py   ·   --rollback undoes."""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'TRADE_SIDE_20261216'
PARENT = 'TRADES_CHANNEL_20261216'
PARENT_FILE = 'monitor_server/trade_relay.py'
TESTS = [
 [
  "backend",
  [
   "python3",
   "app/monitor/test_monitor_ship.py"
  ]
 ],
 [
  "monitor_server",
  [
   "python3",
   "test_trade_relay.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "backend/app/monitor/tap.py": [
  [
   "def trade(kind: str, data: dict) -> Optional[int]:\n",
   "def _action(d: dict) -> str:\n    \"\"\"# ── TRADE_SIDE_20261216 ── (TD-253) BUY or SELL for a single-leg trade, from what the caller gave:\n    action, trade_direction / direction (LONG / SHORT), or a side that already says BUY / SELL; else \"\".\"\"\"\n    for k in (\"action\", \"trade_direction\", \"direction\", \"side\"):\n        v = str(d.get(k) or \"\").strip().upper()\n        if v in (\"BUY\", \"LONG\"):\n            return \"BUY\"\n        if v in (\"SELL\", \"SHORT\"):\n            return \"SELL\"\n    return \"\"\n\n\ndef trade(kind: str, data: dict) -> Optional[int]:\n",
   1
  ],
  [
   "            \"note\": _s(d.get(\"note\"), 300),\n        })\n    except Exception:\n        return None\n\n\ndef _leg(",
   "            \"note\": _s(d.get(\"note\"), 300),\n            \"action\": _action(d),   # ── TRADE_SIDE_20261216 ──\n        })\n    except Exception:\n        return None\n\n\ndef _leg(",
   1
  ]
 ],
 "backend/app/engine/ic/ic_group_manager.py": [
  [
   "                \"symbol\": leg.symbol, \"side\": aid,\n",
   "                \"symbol\": leg.symbol, \"side\": aid,\n                \"action\": getattr(leg, \"action\", \"\") or \"BUY\",   # ── TRADE_SIDE_20261216 ── (TD-253) adjustments are bought legs\n",
   1
  ]
 ],
 "monitor_server/trade_relay.py": [
  [
   "def _entry_detail(items: List[Dict[str, Any]]) -> str:\n",
   "def _act(d: Dict[str, Any]) -> str:\n    \"\"\"# ── TRADE_SIDE_20261216 ── (TD-253) 'BUY ' / 'SELL ' for a single leg: the app's action (v12.0.78+), else a side\n    that says it; an older app that sent neither shows no word.\"\"\"\n    for k in (\"action\", \"side\"):\n        v = str(d.get(k) or \"\").strip().upper()\n        if v in (\"BUY\", \"LONG\"):\n            return \"BUY \"\n        if v in (\"SELL\", \"SHORT\"):\n            return \"SELL \"\n    return \"\"\n\n\ndef _entry_detail(items: List[Dict[str, Any]]) -> str:\n",
   1
  ],
  [
   "            singles.append(short(d.get(\"symbol\")) + (f\" @ {_num(px)}\" if px is not None else \"\"))\n",
   "            singles.append(_act(d) + short(d.get(\"symbol\")) + (f\" @ {_num(px)}\" if px is not None else \"\"))   # ── TRADE_SIDE_20261216 ──\n",
   1
  ]
 ],
 "backend/app/monitor/test_monitor_ship.py": [
  [
   "\nshutil.rmtree(TMP, ignore_errors=True)\nprint(f\"\\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({36 - len(FAILS)}/36)\")   # ── FLEET_LEDGER_20261215 ──\n",
   "\n# ── TRADE_SIDE_20261216 ── (TD-253) BUY / SELL travels with a single-leg trade\nfresh(\"side\")\nfor d in ({\"action\": \"buy\"}, {\"trade_direction\": \"SHORT\"}, {\"side\": \"SELL\"}, {\"side\": \"L2A\"}):\n    tap.trade(\"TRADE_ENTRY\", {\"strategy_id\": \"IC_V4\", \"symbol\": \"NIFTY26D2225450PE\", \"mode\": \"live\", **d})\nacts = [r[\"data\"].get(\"action\") for r in outbox.pending(10)]\ncheck(\"TC-MON-0037 a single-leg trade carries action BUY / SELL (from action, trade_direction LONG/SHORT or a BUY/SELL side); \"\n      \"a leg name like L2A gives none\",\n      acts == [\"BUY\", \"SELL\", \"SELL\", \"\"], acts)\n\nshutil.rmtree(TMP, ignore_errors=True)\nprint(f\"\\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({37 - len(FAILS)}/37)\")   # ── TRADE_SIDE_20261216 ──\n",
   1
  ]
 ],
 "monitor_server/test_trade_relay.py": [
  [
   "\n# ── silent send ─",
   "\n# ── TRADE_SIDE_20261216 ── (TD-253) single-leg lines say BUY or SELL\ntrade_relay._reset_for_tests()\nadj = {\"kind\": \"TRADE_ENTRY\", \"ts\": NOW, \"data\": {\"strategy_id\": \"IC_V4\", \"codename\": \"Icefield\", \"side\": \"L2A\",\n                                                  \"action\": \"BUY\", \"symbol\": \"NIFTY26D2225450PE\", \"qty\": 130,\n                                                  \"entry_price\": 82.35}}\nold = dict(adj, data={k: v for k, v in adj[\"data\"].items() if k != \"action\"})\ntma_short = dict(TMA, data=dict(TMA[\"data\"], side=\"SHORT\"))\ntrade_relay.add(VPS, [adj], NOW)\ntrade_relay.add(RAVI, [old], NOW)\ntrade_relay.add({\"key\": \"K9\", \"label\": \"Arun\"}, [tma_short], NOW)\nmsgs = trade_relay.take(NOW, force=True)\ncheck(\"TC-FLTRD-0011 a single-leg line says BUY or SELL (the app's action, or a side that says it); an older app \"\n      \"that sent neither shows no word\",\n      msgs == [\"🟢 <b>09:18 · LIVE entries</b>\\nDhivakar VPS · Icefield ×130 · BUY 25450PE @ 82.35\\n\"\n               \"Ravi &lt;b&gt; · Icefield ×130 · 25450PE @ 82.35\\nArun · Timberwolf ×65 · SELL 25900PE @ 101.20\"], msgs)\n\n# ── silent send ─",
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
