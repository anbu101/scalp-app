#!/usr/bin/env python3
"""VPS_ONBOARD_FLAGS_20261215 — VPS installer: --ts-authkey, --hostname, --license-key (TD-230; onboarding piece 1 of 9).

The droplet will run the installer unattended (TD-231): the server joins Anbu's tailnet with a one-use auth key (no link
to open), is named scalp-<name>, and is licensed before the installer returns. Licensing goes through the running app's
/system/license/activate (a key file alone is not activated: the server refuses heartbeats for it), then one restart so
the licensed strategies start. Flags are validated before anything runs; a re-run with the same key changes nothing.
Files: vps/install-scalp-vps.sh, vps/test_vps_update.py (TC-VPS-0023..0032), docs/VPS_MODE.md.
Usage: python3 apply_vps_onboard_flags.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'VPS_ONBOARD_FLAGS_20261215'
PARENT = 'KITE_IPV4_20261215'
PARENT_FILE = 'vps/install-scalp-vps.sh'
TESTS = [
 [
  ".",
  [
   "python3",
   "vps/test_vps_update.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "vps/install-scalp-vps.sh": [
  [
   "#                            ── VPS_PIN_BACKUP_20261208 ── (TD-174) Min App Ver release; nightly backups\n",
   "#                            ── VPS_PIN_BACKUP_20261208 ── (TD-174) Min App Ver release; nightly backups\n#                            ── VPS_ONBOARD_FLAGS_20261215 ── (TD-230) --ts-authkey / --hostname / --license-key\n",
   1
  ],
  [
   "#   --no-tailscale         skip Tailscale and Funnel (the UI is then unreachable until you add it)\n",
   "#   --no-tailscale         skip Tailscale and Funnel (the UI is then unreachable until you add it)\n#   --ts-authkey K         sign in to Tailscale with a one-use auth key: no link to open (unattended installs)\n#   --hostname N           the server's Tailscale machine name, e.g. scalp-ravi (lowercase letters, digits, hyphens)\n#   --license-key K        activate the licence SCLP-XXXX-XXXX-XXXX once the app answers, then restart it once\n",
   1
  ],
  [
   "VERSION=\"\"; TARBALL=\"\"; SIG=\"\"; PUBKEY=\"\"; HARDEN=1; TAILSCALE=1; UNINSTALL=0\n",
   "VERSION=\"\"; TARBALL=\"\"; SIG=\"\"; PUBKEY=\"\"; HARDEN=1; TAILSCALE=1; UNINSTALL=0\nTS_AUTHKEY=\"\"; TS_HOSTNAME=\"\"; LICENSE_KEY=\"\"   # VPS_ONBOARD_FLAGS_20261215\n",
   1
  ],
  [
   "    --no-tailscale) TAILSCALE=0; shift ;;\n",
   "    --no-tailscale) TAILSCALE=0; shift ;;\n    --ts-authkey) TS_AUTHKEY=\"$2\"; shift 2 ;;\n    --hostname) TS_HOSTNAME=\"$2\"; shift 2 ;;\n    --license-key) LICENSE_KEY=\"$2\"; shift 2 ;;\n",
   1
  ],
  [
   "    -h|--help) sed -n '2,25p' \"$0\"; exit 0 ;;\n",
   "    -h|--help) sed -n '2,30p' \"$0\"; exit 0 ;;\n",
   1
  ],
  [
   "if [ -n \"$TARBALL\" ] && [ -z \"$SIG\" ]; then die \"--tarball needs --sig\"; fi\n",
   "if [ -n \"$TARBALL\" ] && [ -z \"$SIG\" ]; then die \"--tarball needs --sig\"; fi\n# ── VPS_ONBOARD_FLAGS_20261215 (TD-230): the unattended-onboarding flags are checked before anything runs ──\nif [ -n \"$TS_HOSTNAME\" ] && ! printf '%s' \"$TS_HOSTNAME\" | grep -qE '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$'; then\n  die \"--hostname must be lowercase letters, digits and hyphens (for example scalp-ravi): ${TS_HOSTNAME}\"\nfi\nif [ -n \"$LICENSE_KEY\" ]; then\n  LICENSE_KEY=\"$(printf '%s' \"$LICENSE_KEY\" | tr '[:lower:]' '[:upper:]')\"\n  printf '%s' \"$LICENSE_KEY\" | grep -qE '^SCLP(-[A-Z0-9]{4}){3}$' || die \"--license-key must look like SCLP-XXXX-XXXX-XXXX\"\nfi\nif [ \"$TAILSCALE\" = 0 ] && { [ -n \"$TS_AUTHKEY\" ] || [ -n \"$TS_HOSTNAME\" ]; }; then\n  warn \"--no-tailscale given: --ts-authkey / --hostname are ignored\"\nfi\n",
   1
  ],
  [
   "  if ! tailscale status >/dev/null 2>&1; then\n    echo \"   Sign this server in to YOUR tailnet: open the link below on your Mac/phone.\"\n    tailscale up\n  fi\n",
   "  # >>> tailscale-signin — VPS_ONBOARD_FLAGS_20261215 (TD-230); vps/test_vps_update.py runs this block\n  # --ts-authkey signs the server in without anyone opening a link (unattended onboarding from the\n  # droplet); --hostname names it on the tailnet. On a server already signed in only the name is set.\n  if ! tailscale status >/dev/null 2>&1; then\n    if [ -n \"$TS_AUTHKEY\" ]; then\n      # shellcheck disable=SC2086\n      tailscale up --authkey=\"$TS_AUTHKEY\" ${TS_HOSTNAME:+--hostname=$TS_HOSTNAME} \\\n        || die \"tailscale up with the auth key failed (key expired or already used?) — make a new one and run this again\"\n      ok \"signed in to the tailnet with the auth key${TS_HOSTNAME:+ as ${TS_HOSTNAME}}\"\n    else\n      echo \"   Sign this server in to YOUR tailnet: open the link below on your Mac/phone.\"\n      # shellcheck disable=SC2086\n      tailscale up ${TS_HOSTNAME:+--hostname=$TS_HOSTNAME}\n    fi\n  elif [ -n \"$TS_HOSTNAME\" ]; then\n    tailscale set --hostname=\"$TS_HOSTNAME\" && ok \"Tailscale machine name set to ${TS_HOSTNAME}\"\n  fi\n  # <<< tailscale-signin\n",
   1
  ],
  [
   "  warn \"not answering yet — look at: journalctl -u scalp -n 50\"\nfi\n\nIP=\"$(ip -4",
   "  warn \"not answering yet — look at: journalctl -u scalp -n 50\"\nfi\n\n# >>> license-activate — VPS_ONBOARD_FLAGS_20261215 (TD-230); vps/test_vps_update.py runs this block\n# Writing license_key.txt alone would not do: the licence server answers heartbeats for a key only\n# after /activate bound it to this machine. So activate through the running app's own endpoint, then\n# restart it once: strategies launch at app start from the licence it has (docs/VPS_MODE.md, 2a).\nif [ -n \"$LICENSE_KEY\" ]; then\n  say \"Licence\"\n  LIC_DIR=\"${HOME_DIR}/.scalp-app/license\"\n  if [ \"$(cat \"${LIC_DIR}/license_key.txt\" 2>/dev/null)\" = \"$LICENSE_KEY\" ] && [ -s \"${LIC_DIR}/token.jwt\" ]; then\n    ok \"licence ${LICENSE_KEY} already activated on this server\"\n  else\n    LIC_OUT=\"$(curl -fsS --max-time 20 -H 'Content-Type: application/json' -d \"{\\\"key\\\":\\\"${LICENSE_KEY}\\\"}\" \\\n      \"${SCALP_APP_API:-http://127.0.0.1:${PORT}}/system/license/activate\" 2>/dev/null \\\n      || echo '{\"status\":\"error\",\"message\":\"the app did not answer\"}')\"\n    LIC_STATUS=\"$(printf '%s' \"$LIC_OUT\" | python3 -c 'import sys,json; print(json.load(sys.stdin).get(\"status\",\"\"))' 2>/dev/null || echo error)\"\n    LIC_MSG=\"$(printf '%s' \"$LIC_OUT\" | python3 -c 'import sys,json; print(json.load(sys.stdin).get(\"message\",\"\"))' 2>/dev/null || true)\"\n    if [ \"$LIC_STATUS\" = \"ok\" ]; then\n      ok \"licence activated — restarting the app so the licensed strategies start\"\n      systemctl restart scalp.service\n      if runuser -u \"$APP_USER\" -- env HOME=\"$HOME_DIR\" python3 \"${HOME_DIR}/current/vps/scalp_vps_update.py\" \\\n           wait-healthy --version \"$CUR\" --timeout 180 >/dev/null; then\n        ok \"healthy and licensed on v${CUR}\"\n      else\n        warn \"not answering yet after the restart — look at: journalctl -u scalp -n 50\"\n      fi\n    else\n      warn \"licence NOT activated (${LIC_STATUS}: ${LIC_MSG:-no message}) — enter the key in the app, or run this again with --license-key\"\n    fi\n  fi\nfi\n# <<< license-activate\n\nIP=\"$(ip -4",
   1
  ],
  [
   "echo \"   Kite IP whitelist:     ${IP:-<the server public IP>}   (only when this server places LIVE orders)\"\n",
   "echo \"   Kite IP whitelist:     ${IP:-<the server public IP>}   (only when this server places LIVE orders)\"\n[ -n \"$LICENSE_KEY\" ] || echo \"   Licence:               enter the key in the app, or run this again with --license-key SCLP-…\"\n",
   1
  ]
 ],
 "vps/test_vps_update.py": [
  [
   "# ── VPS_SSH_FALLBACK_20261208 ── (DEF-141) TC-VPS-0016…0019 installer SSH block\n",
   "# ── VPS_SSH_FALLBACK_20261208 ── (DEF-141) TC-VPS-0016…0019 installer SSH block\n# ── KITE_IPV4_20261215 ── (DEF-174) TC-VPS-0020…0022 installer IPv4-preference block\n# ── VPS_ONBOARD_FLAGS_20261215 ── (TD-230) TC-VPS-0023…0032 installer --ts-authkey / --hostname / --license-key\n",
   1
  ],
  [
   "\nprint(f\"\\n{OK[0]} passed, {len(FAILS)} failed\")",
   "\n\n# ── VPS_ONBOARD_FLAGS_20261215 (TD-230): --ts-authkey / --hostname / --license-key ──\nTS_BLOCK = SSH_SRC[SSH_SRC.index(\"  # >>> tailscale-signin\"):SSH_SRC.index(\"  # <<< tailscale-signin\")]\nLIC_BLOCK = SSH_SRC[SSH_SRC.index(\"# >>> license-activate\"):SSH_SRC.index(\"# <<< license-activate\")]\nPRELUDE = (\"set -euo pipefail\\nok() { echo \\\"OK $*\\\"; }\\nwarn() { echo \\\"WARN $*\\\"; }\\nsay() { echo \\\"== $*\\\"; }\\n\"\n           \"die() { echo \\\"DIE $*\\\" >&2; exit 1; }\\n\")\n\n\ndef stub(t, name, body):\n    (t / \"bin\" / name).write_text(\"#!/bin/sh\\n\" + body + \"\\n\")\n    (t / \"bin\" / name).chmod(0o755)\n\n\ndef run_ts_block(signed_in, authkey=\"\", hostname=\"\", up_rc=0):\n    t = Path(tempfile.mkdtemp(prefix=\"vps_ts_\"))\n    (t / \"bin\").mkdir()\n    stub(t, \"tailscale\", f'echo \"$*\" >> {t}/ts.log\\ncase \"$1\" in status) exit {0 if signed_in else 1} ;; up) exit {up_rc} ;; esac\\nexit 0')\n    script = PRELUDE + f'TS_AUTHKEY=\"{authkey}\"\\nTS_HOSTNAME=\"{hostname}\"\\n' + TS_BLOCK + \"\\necho END\\n\"\n    r = subprocess.run([\"bash\", \"-c\", script], env=dict(os.environ, PATH=f\"{t}/bin:\" + os.environ[\"PATH\"]),\n                       capture_output=True, text=True)\n    log = (t / \"ts.log\").read_text() if (t / \"ts.log\").exists() else \"\"\n    return r, log\n\n\nr23, log23 = run_ts_block(False, authkey=\"tskey-auth-abc\", hostname=\"scalp-ravi\")\ncheck(\"TC-VPS-0023 installer: signed out + --ts-authkey + --hostname -> `tailscale up --authkey=… --hostname=…` (no link to open), \"\n      \"reports the sign-in, no `tailscale set`\",\n      r23.returncode == 0 and \"up --authkey=tskey-auth-abc --hostname=scalp-ravi\" in log23 and \"set \" not in log23\n      and \"signed in to the tailnet with the auth key as scalp-ravi\" in r23.stdout and \"open the link\" not in r23.stdout,\n      (r23.returncode, r23.stdout, r23.stderr, log23))\nr24, log24 = run_ts_block(True, hostname=\"scalp-ravi\")\ncheck(\"TC-VPS-0024 installer: already signed in + --hostname -> only `tailscale set --hostname=…`, no `tailscale up`\",\n      r24.returncode == 0 and \"set --hostname=scalp-ravi\" in log24 and \"up\" not in log24.replace(\"status\", \"\")\n      and \"machine name set to scalp-ravi\" in r24.stdout, (r24.returncode, r24.stdout, log24))\nr25, log25 = run_ts_block(False)\ncheck(\"TC-VPS-0025 installer: signed out with no auth key -> the interactive `tailscale up` with the 'open the link' message, as before\",\n      r25.returncode == 0 and log25.strip().splitlines()[-1] == \"up\" and \"open the link below\" in r25.stdout, (r25.returncode, r25.stdout, log25))\nr26, log26 = run_ts_block(False, authkey=\"tskey-auth-old\", up_rc=1)\ncheck(\"TC-VPS-0026 installer: a refused auth key stops the install with a message naming the key (expired or used)\",\n      r26.returncode == 1 and \"auth key failed\" in r26.stderr and \"END\" not in r26.stdout, (r26.returncode, r26.stdout, r26.stderr))\n\n\ndef run_lic_block(key=\"SCLP-AAAA-BBBB-CCCC\", cur_key=None, token=False, answer='{\"status\":\"ok\",\"message\":\"Activated\"}',\n                  curl_rc=0, healthy=True):\n    t = Path(tempfile.mkdtemp(prefix=\"vps_lic_\"))\n    (t / \"bin\").mkdir()\n    lic = t / \".scalp-app\" / \"license\"\n    lic.mkdir(parents=True)\n    if cur_key is not None:\n        (lic / \"license_key.txt\").write_text(cur_key)\n    if token:\n        (lic / \"token.jwt\").write_text(\"x.y.z\")\n    stub(t, \"curl\", f'echo \"$*\" >> {t}/curl.log\\n[ {curl_rc} -eq 0 ] || exit {curl_rc}\\nprintf %s \\'{answer}\\'')\n    stub(t, \"systemctl\", f'echo \"$*\" >> {t}/systemctl.log')\n    stub(t, \"runuser\", f'echo \"$*\" >> {t}/runuser.log\\nexit {0 if healthy else 1}')\n    script = PRELUDE + f'HOME_DIR=\"{t}\"\\nAPP_USER=scalp\\nPORT=47321\\nCUR=12.0.72\\nLICENSE_KEY=\"{key}\"\\n' + LIC_BLOCK + \"\\necho END\\n\"\n    r = subprocess.run([\"bash\", \"-c\", script], env=dict(os.environ, PATH=f\"{t}/bin:\" + os.environ[\"PATH\"]),\n                       capture_output=True, text=True)\n    rd = lambda n: (t / n).read_text() if (t / n).exists() else \"\"   # noqa: E731\n    return r, rd(\"curl.log\"), rd(\"systemctl.log\"), rd(\"runuser.log\")\n\n\nr27, c27, s27, u27 = run_lic_block()\ncheck(\"TC-VPS-0027 installer: --license-key on a fresh server -> POST /system/license/activate with the key through the running \"\n      \"app, then one `systemctl restart scalp.service` and a wait-healthy; reports 'healthy and licensed'\",\n      r27.returncode == 0 and \"END\" in r27.stdout and 'http://127.0.0.1:47321/system/license/activate' in c27\n      and '{\"key\":\"SCLP-AAAA-BBBB-CCCC\"}' in c27 and s27.strip() == \"restart scalp.service\"\n      and \"wait-healthy --version 12.0.72\" in u27 and \"healthy and licensed on v12.0.72\" in r27.stdout,\n      (r27.returncode, r27.stdout, r27.stderr, c27, s27, u27))\nr28, c28, s28, u28 = run_lic_block(cur_key=\"SCLP-AAAA-BBBB-CCCC\", token=True)\ncheck(\"TC-VPS-0028 installer: run again with the same key already activated (key file + token) -> no activate call, no restart, \"\n      \"'already activated'\",\n      r28.returncode == 0 and c28 == \"\" and s28 == \"\" and \"already activated\" in r28.stdout, (r28.returncode, r28.stdout, c28, s28))\nr29, c29, s29, u29 = run_lic_block(answer='{\"status\":\"revoked\",\"message\":\"License revoked\"}')\ncheck(\"TC-VPS-0029 installer: a denied activation -> no restart, the install still finishes, the warning carries the server's \"\n      \"status and message\",\n      r29.returncode == 0 and \"END\" in r29.stdout and s29 == \"\" and \"licence NOT activated (revoked: License revoked)\" in r29.stdout,\n      (r29.returncode, r29.stdout, s29))\nr30, c30, s30, u30 = run_lic_block(curl_rc=7)\ncheck(\"TC-VPS-0030 installer: the app not answering the activate call -> no restart, warning says the app did not answer\",\n      r30.returncode == 0 and s30 == \"\" and \"the app did not answer\" in r30.stdout, (r30.returncode, r30.stdout, r30.stderr))\nr31, c31, s31, u31 = run_lic_block(cur_key=\"SCLP-AAAA-BBBB-CCCC\", token=False)\ncheck(\"TC-VPS-0031 installer: a key file with no token (written but never activated) is activated again, not treated as done\",\n      r31.returncode == 0 and \"/system/license/activate\" in c31 and \"restart scalp.service\" in s31, (r31.returncode, c31, s31))\nHELP = \"\\n\".join(SSH_SRC.splitlines()[1:30])\ncheck(\"TC-VPS-0032 installer: the three flags are parsed and shown by --help with the other options\",\n      all(f\"{o}) {v}=\\\"$2\\\"; shift 2 ;;\" in SSH_SRC for o, v in ((\"--ts-authkey\", \"TS_AUTHKEY\"), (\"--hostname\", \"TS_HOSTNAME\"), (\"--license-key\", \"LICENSE_KEY\")))\n      and \"sed -n '2,30p'\" in SSH_SRC and all(o in HELP for o in (\"--ts-authkey\", \"--hostname\", \"--license-key\", \"--uninstall\"))\n      and \"grep -qE '^SCLP(-[A-Z0-9]{4}){3}$'\" in SSH_SRC, HELP)\n\nprint(f\"\\n{OK[0]} passed, {len(FAILS)} failed\")",
   1
  ]
 ],
 "docs/VPS_MODE.md": [
  [
   "   The installer needs these flags added: `--ts-authkey` (runs `tailscale up --authkey`, no\n   link to open), `--hostname`, and `--license-key` (writes `~/.scalp-app/license/license_key.txt`\n   so the app starts already licensed).\n",
   "   The installer has these flags since 15 Dec (VPS_ONBOARD_FLAGS_20261215, TD-230): `--ts-authkey`\n   (runs `tailscale up --authkey`, no link to open), `--hostname` (`tailscale set --hostname` on a\n   server already signed in), and `--license-key` (once the app answers, activates through its own\n   `/system/license/activate`, then restarts it once so the licensed strategies start; writing\n   `license_key.txt` alone would not do, the server refuses heartbeats for a key never activated).\n   A run with the same key again changes nothing. Tests TC-VPS-0023…0032.\n",
   1
  ],
  [
   "1. Installer: `--ts-authkey`, `--hostname`, `--license-key` (small).\n",
   "1. ~~Installer: `--ts-authkey`, `--hostname`, `--license-key` (small).~~ **Done 15 Dec** (TD-230).\n",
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
