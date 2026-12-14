#!/usr/bin/env python3
# =====================================================================
#  apply_recorder_off_vps.py  —  fence RECORDER_OFF_VPS_20261215
#
#  Anbu, 15 Dec 2026: "The recorder should not run on Dhivakar's VPS — we are not going to backtest in a VPS."
#  The NIFTY data recorder ran wherever the licence is admin (the VPS pilot has one), so it tried its catch-up
#  pulls every 10 minutes overnight on the VPS and logged "pass stopped … no Kite session" each time.
#   - rec_jobs.enabled(): OFF on a systemd-supervised install (SCALP_SUPERVISED=systemd — every VPS unit sets it),
#     ON elsewhere; the recorder settings file ("enabled": true/false) overrides; SCALP_RECORDER=on|off wins over both.
#   - active() = admin licence AND enabled(): gates the driver and the 09:14 config snapshot; says so once in the log.
#   - /api/recorder/settings takes enabled; /api/recorder/status reports it.
#  Tests TC-REC-0137 … 0139. Ships in the next release; the VPS picks it up with scalp-update install.
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_recorder_off_vps.py     (--rollback undoes)
# =====================================================================
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'RECORDER_OFF_VPS_20261215'
PARENT = ''
PARENT_FILE = 'backend/app/recorder/rec_jobs.py'
TESTS = [
 [
  "backend",
  [
   "python3",
   "app/recorder/test_recorder.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "backend/app/recorder/rec_jobs.py": [
  [
   "def is_admin() -> bool:\n    try:\n        from app.license import license_state\n        return license_state.ui_level() == \"admin\"\n    except Exception:\n        return False\n",
   "def is_admin() -> bool:\n    try:\n        from app.license import license_state\n        return license_state.ui_level() == \"admin\"\n    except Exception:\n        return False\n\n\n_OFF_SAID = [False]\n\n\ndef enabled() -> bool:\n    \"\"\"── RECORDER_OFF_VPS_20261215 ── The recorder records on the admin Mac. On a systemd-supervised install (a VPS)\n    it is OFF unless the recorder settings say \"enabled\": true; SCALP_RECORDER=on|off wins over both.\"\"\"\n    env = os.environ.get(\"SCALP_RECORDER\", \"\").strip().lower()\n    if env in (\"0\", \"off\", \"false\", \"no\"):\n        return False\n    if env in (\"1\", \"on\", \"true\", \"yes\"):\n        return True\n    s = load_settings().get(\"enabled\")\n    if isinstance(s, bool):\n        return s\n    return os.environ.get(\"SCALP_SUPERVISED\", \"\").strip().lower() != \"systemd\"\n\n\ndef active() -> bool:\n    \"\"\"May record here: an admin licence AND the recorder switched on (said once in the audit log when it is not).\"\"\"\n    if not is_admin():\n        return False\n    if not enabled():\n        if not _OFF_SAID[0]:\n            _OFF_SAID[0] = True\n            _audit('off on this install (a systemd service — recording is the admin Mac\\'s job): no pulls, no snapshots; '\n                   'recorder settings {\"enabled\": true} or SCALP_RECORDER=on turns it on')\n        return False\n    return True\n",
   1
  ],
  [
   "        if not is_admin():\n",
   "        if not active():\n",
   2
  ]
 ],
 "backend/app/recorder/rec_routes.py": [
  [
   "    keep: Optional[int] = None\n",
   "    keep: Optional[int] = None\n    enabled: Optional[bool] = None   # ── RECORDER_OFF_VPS_20261215 ── off on a VPS unless true\n",
   1
  ],
  [
   "        new[\"keep\"] = int(req.keep)\n",
   "        new[\"keep\"] = int(req.keep)\n    if req.enabled is not None:\n        new[\"enabled\"] = bool(req.enabled)\n",
   1
  ],
  [
   "\"keep\": int(RJ.load_settings().get(\"keep\") or RJ.BACKUP_KEEP_DEFAULT), \"days\": []}",
   "\"keep\": int(RJ.load_settings().get(\"keep\") or RJ.BACKUP_KEEP_DEFAULT), \"enabled\": RJ.enabled(), \"days\": []}",
   1
  ]
 ],
 "backend/app/recorder/test_recorder.py": [
  [
   "print(f\"\\n{PASSES[0]} passed, {len(FAILS)} failed\")\n",
   "\n# ── RECORDER_OFF_VPS_20261215 ── the recorder is off on a systemd-supervised install (a VPS) unless switched on ──\n_env0 = {k: os.environ.pop(k, None) for k in (\"SCALP_RECORDER\", \"SCALP_SUPERVISED\")}\n_spth = RJ.settings_path()\n_old_settings = _spth.read_text() if _spth.exists() else None\n_s0 = RJ.load_settings()\n_s0.pop(\"enabled\", None)\n_spth.parent.mkdir(parents=True, exist_ok=True)\n_spth.write_text(json.dumps(_s0))\non_mac = RJ.enabled()\nos.environ[\"SCALP_SUPERVISED\"] = \"systemd\"\noff_vps = not RJ.enabled()\nos.environ[\"SCALP_RECORDER\"] = \"on\"\nvps_env_on = RJ.enabled()\nos.environ[\"SCALP_RECORDER\"] = \"off\"\nos.environ.pop(\"SCALP_SUPERVISED\")\nmac_env_off = not RJ.enabled()\nos.environ.pop(\"SCALP_RECORDER\")\nos.environ[\"SCALP_SUPERVISED\"] = \"systemd\"\nRJ.save_settings({\"enabled\": True})\nvps_setting_on = RJ.enabled()\ncheck(\"TC-REC-0137 the recorder is ON on a Mac (relauncher) and OFF on a systemd-supervised install (a VPS) by default; \"\n      \"the recorder setting enabled: true switches a VPS on; SCALP_RECORDER=on|off wins over both\",\n      on_mac and off_vps and vps_env_on and mac_env_off and vps_setting_on, (on_mac, off_vps, vps_env_on, mac_env_off, vps_setting_on))\n_said = []\n_audit0, _spawn0, _adm0 = RJ._audit, RJ._spawn, RJ.is_admin\nRJ._audit = lambda m: _said.append(m)\nRJ._spawn = lambda *a, **k: _said.append(\"SPAWN\")\nRJ.is_admin = lambda: True\nRJ._OFF_SAID[0] = False\nRJ.save_settings({\"enabled\": False})\nRJ.recorder_driver_job()\nRJ.recorder_driver_job()\noff_spawns = _said.count(\"SPAWN\")\noff_notes = [m for m in _said if \"off on this install\" in m]\nRJ.save_settings({\"enabled\": True})\nRJ.recorder_driver_job()\non_spawns = _said.count(\"SPAWN\")\nRJ._audit, RJ._spawn, RJ.is_admin = _audit0, _spawn0, _adm0\ncheck(\"TC-REC-0138 the driver spawns no pass while the recorder is off, says so once in the audit log, and runs again once it is on\",\n      off_spawns == 0 and len(off_notes) == 1 and on_spawns == 1, (off_spawns, len(off_notes), on_spawns))\nfrom app.recorder import rec_routes as RR   # noqa: E402\n_st139 = RR.settings(RR.SettingsReq(enabled=False))[\"settings\"]\ncheck(\"TC-REC-0139 the recorder settings API takes enabled: true / false and the status reports it\",\n      _st139.get(\"enabled\") is False and RR.status()[\"enabled\"] is False\n      and RR.settings(RR.SettingsReq(enabled=True))[\"settings\"][\"enabled\"] is True, _st139)\nfor _k, _v in _env0.items():\n    if _v is None:\n        os.environ.pop(_k, None)\n    else:\n        os.environ[_k] = _v\nif _old_settings is None:\n    _spth.unlink(missing_ok=True)\nelse:\n    _spth.write_text(_old_settings)\n\nprint(f\"\\n{PASSES[0]} passed, {len(FAILS)} failed\")\n",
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
