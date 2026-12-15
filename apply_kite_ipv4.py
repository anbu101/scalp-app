#!/usr/bin/env python3
"""KITE_IPV4_20261215 — VPS mode: prefer IPv4 for outbound connections (DEF-174, TD-229).

Kite Connect whitelists a VPS by its IPv4; a Hostinger box also has a public IPv6 and reaches api.kite.trade over IPv6
first, so Zerodha refuses the order. Ionic's first LIVE entry on Dhivakar's VPS (15 Dec 2026) failed this way. His VPS
was fixed by hand the same day; this makes the installer do it (vps/install-scalp-vps.sh: `precedence ::ffff:0:0/96  100`
in /etc/gai.conf, idempotent, backup kept) and records it in docs/VPS_MODE.md (sections 2a, 4, 11, 12).
Tests: TC-VPS-0020..0022 (vps/test_vps_update.py). Usage: python3 apply_kite_ipv4.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'KITE_IPV4_20261215'
PARENT = 'VPS_SSH_FALLBACK_20261208'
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
   "ok \"timezone $(timedatectl show -p Timezone --value 2>/dev/null || echo '?')\"\n",
   "ok \"timezone $(timedatectl show -p Timezone --value 2>/dev/null || echo '?')\"\n\n  # >>> ipv4-preference  (KITE_IPV4_20261215, DEF-174)\n  # Kite Connect whitelists this VPS by its IPv4. A box that also has a public IPv6 reaches api.kite.trade over\n  # IPv6 first and Zerodha refuses the order (\"IP … is not allowed to place orders for this app\"). Prefer IPv4 for\n  # outbound connections (glibc getaddrinfo). Idempotent; a backup of the file is kept. Not skipped by --no-harden.\nGAI=\"${SCALP_GAI_CONF:-/etc/gai.conf}\"\nif grep -qE '^precedence ::ffff:0:0/96 +100' \"$GAI\" 2>/dev/null; then\n  ok \"IPv4 preferred for outbound connections (already set in ${GAI})\"\nelse\n  if [ -f \"$GAI\" ] && [ ! -f \"${GAI}.bak-KITE_IPV4_20261215\" ]; then cp \"$GAI\" \"${GAI}.bak-KITE_IPV4_20261215\"; fi\n  printf '\\n# KITE_IPV4_20261215: prefer IPv4 for outbound connections — Kite Connect whitelists this VPS by its IPv4;\\n# over IPv6 Zerodha refuses orders (IC_V4 LIVE entry, 15 Dec 2026). Written by install-scalp-vps.sh.\\nprecedence ::ffff:0:0/96  100\\n' >> \"$GAI\"\n  ok \"IPv4 preferred for outbound connections (${GAI}) — Kite's IP whitelist holds the IPv4; restart the app if it was running\"\nfi\n  # <<< ipv4-preference\n",
   1
  ]
 ],
 "vps/test_vps_update.py": [
  [
   "\nprint(f\"\\n{OK[0]} passed, {len(FAILS)} failed\")",
   "\n\n# ── KITE_IPV4_20261215 (DEF-174): the installer's IPv4-preference block, run on a temp gai.conf ──\nGAI_BLOCK = SSH_SRC[SSH_SRC.index(\"  # >>> ipv4-preference\"):SSH_SRC.index(\"  # <<< ipv4-preference\")]\n\n\ndef run_gai_block(prev):\n    t = Path(tempfile.mkdtemp(prefix=\"vps_gai_\"))\n    gai = t / \"gai.conf\"\n    if prev is not None:\n        gai.write_text(prev)\n    script = \"set -euo pipefail\\nok() { echo \\\"OK $*\\\"; }\\nwarn() { echo \\\"WARN $*\\\"; }\\n\" + GAI_BLOCK + \"\\necho END\\n\"\n    r = subprocess.run([\"bash\", \"-c\", script], env=dict(os.environ, SCALP_GAI_CONF=str(gai)), capture_output=True, text=True)\n    return r, (gai.read_text() if gai.exists() else None), (gai.parent / \"gai.conf.bak-KITE_IPV4_20261215\").exists()\n\n\nr20, conf20, bak20 = run_gai_block(\"#\\n# Configuration for getaddrinfo(3).\\n#precedence ::ffff:0:0/96  100\\n\")\ncheck(\"TC-VPS-0020 installer: on a stock gai.conf (the IPv4 line only as a comment) it appends `precedence ::ffff:0:0/96  100` \"\n      \"with the KITE_IPV4 note, keeps a backup, and says Kite's whitelist holds the IPv4\",\n      r20.returncode == 0 and \"END\" in r20.stdout and conf20.rstrip().endswith(\"precedence ::ffff:0:0/96  100\")\n      and conf20.startswith(\"#\\n# Configuration for getaddrinfo(3).\\n\") and \"KITE_IPV4_20261215\" in conf20 and bak20\n      and \"IPv4 preferred for outbound connections\" in r20.stdout, (r20.returncode, r20.stdout, r20.stderr, conf20))\nr21, conf21, bak21 = run_gai_block(conf20)\ncheck(\"TC-VPS-0021 installer: run again on a file that already has the line, it changes nothing and reports 'already set'\",\n      r21.returncode == 0 and conf21 == conf20 and not bak21 and \"already set\" in r21.stdout, (r21.returncode, r21.stdout))\nr22, conf22, bak22 = run_gai_block(None)\ncheck(\"TC-VPS-0022 installer: with no gai.conf at all, the file is created with the line and no backup is made\",\n      r22.returncode == 0 and conf22 is not None and \"precedence ::ffff:0:0/96  100\" in conf22 and not bak22, (r22.returncode, r22.stdout))\n\nprint(f\"\\n{OK[0]} passed, {len(FAILS)} failed\")",
   1
  ]
 ],
 "docs/VPS_MODE.md": [
  [
   "- **Anbu's own droplet stays**: it runs the licence server and Fleet Monitor for the whole fleet.\n",
   "- **Anbu's own droplet stays**: it runs the licence server and Fleet Monitor for the whole fleet.\n- **Prefer IPv4 on the VPS** (KITE_IPV4_20261215, DEF-174, 15 Dec 2026). Kite's whitelist holds the VPS's IPv4, but a\n  Hostinger box also has a public IPv6 and reaches `api.kite.trade` over IPv6 first; Zerodha then refuses the order\n  (\"IP … is not allowed to place orders for this app\"). Ionic's first LIVE entry on Dhivakar's VPS failed this way\n  and was unwound, no leg filled. Fix: `precedence ::ffff:0:0/96  100` in `/etc/gai.conf`, then restart the app. The\n  installer writes it now (idempotent, backup kept); Dhivakar's VPS got it by hand the same day. Kite's profile page\n  takes up to two whitelisted IPs, so the IPv6 can be added there as a second line too.\n",
   1
  ],
  [
   "   weekend:** LIVE modes plus a whitelisted relay would mean two engines trading one account.\n\n---\n",
   "   weekend:** LIVE modes plus a whitelisted relay would mean two engines trading one account.\n\n**15 Dec 2026:** v12.0.72 installed via `scalp-update`. Ionic switched to LIVE from the Fleet Monitor Support page\n(confirm box ticked); its first LIVE entry at 09:18 was refused by Zerodha because the VPS reached Kite over its IPv6\nwhile only the IPv4 is whitelisted (DEF-174). Fixed by preferring IPv4 in `/etc/gai.conf` (section 4) and restarting\nthe app; verified Kite is reached from the whitelisted IPv4 as the app user.\n\n---\n",
   1
  ],
  [
   "3. Whitelist the VPS IP at developers.kite.trade (IP whitelist).\n",
   "3. Whitelist the VPS IP at developers.kite.trade (IP whitelist). The installer makes the VPS prefer IPv4 (section 4);\n   check with `curl -s -o /dev/null -w '%{local_ip}\\n' https://api.kite.trade/` that it shows the whitelisted IPv4.\n",
   1
  ],
  [
   "- Kite's IP whitelist: how many IPs per app, and how quickly a change takes effect?\n",
   "- ~~Kite's IP whitelist: how many IPs per app~~ **Two** (the profile page: \"up to 2 IP addresses, one per line\",\n  seen 15 Dec 2026). How quickly a change takes effect is still unknown.\n",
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
