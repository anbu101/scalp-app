#!/usr/bin/env python3
"""SUPPORT_CLI_TLS_20261215 — DEF-176: scalp-support could not reach the portal from Anbu's Mac.

The python.org python3 has no root certificates until "Install Certificates" is run, so every scalp-support call
failed with CERTIFICATE_VERIFY_FAILED (found 15 Dec 2026 while setting up the nightly health task, TD-235).
scalp-support now verifies with certifi's CA bundle when installed, else macOS's /etc/ssl/cert.pem; verification
stays on. Test monitor_server/test_scalp_support_tls.py (TC-LOGAG-0011).
Usage: python3 apply_support_cli_tls.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'SUPPORT_CLI_TLS_20261215'
PARENT = 'LOG_AGENT_20261215'
PARENT_FILE = 'scalp-support'
TESTS = [
 [
  ".",
  [
   "python3",
   "monitor_server/test_scalp_support_tls.py"
  ]
 ],
 [
  ".",
  [
   "python3",
   "monitor_server/test_log_agent.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "scalp-support": [
  [
   "TOKEN_FILE = Path.home() / \".scalp-support\" / \"token\"\n",
   "TOKEN_FILE = Path.home() / \".scalp-support\" / \"token\"\n\n\ndef _tls():\n    \"\"\"── SUPPORT_CLI_TLS_20261215 ── (DEF-176) the CA bundle for the portal's HTTPS. The python.org python3 on a Mac\n    has no root certificates until its \"Install Certificates\" step is run, so every call failed with\n    CERTIFICATE_VERIFY_FAILED. Use certifi's bundle when it is installed, else macOS's own; verification stays on.\"\"\"\n    import ssl\n    try:\n        import certifi\n        return ssl.create_default_context(cafile=certifi.where())\n    except Exception:\n        pass\n    if Path(\"/etc/ssl/cert.pem\").is_file() and not ssl.get_default_verify_paths().cafile:\n        return ssl.create_default_context(cafile=\"/etc/ssl/cert.pem\")\n    return ssl.create_default_context()\n",
   1
  ],
  [
   "        with urllib.request.urlopen(req, timeout=20) as r:\n",
   "        with urllib.request.urlopen(req, timeout=20, context=_tls()) as r:   # ── SUPPORT_CLI_TLS_20261215 ──\n",
   1
  ]
 ]
}

NEW_FILES = {
 "monitor_server/test_scalp_support_tls.py": "# monitor_server/test_scalp_support_tls.py — ── SUPPORT_CLI_TLS_20261215 ── (DEF-176) TC-LOGAG-0011\n# scalp-support must verify the portal's HTTPS certificate on a Mac whose python3 is the\n# python.org build (no root certificates until \"Install Certificates\" is run): it takes\n# certifi's bundle, else macOS's /etc/ssl/cert.pem, else Python's default — and never\n# turns verification off. No network: the context is inspected.\n#   python3 monitor_server/test_scalp_support_tls.py\nimport importlib.machinery\nimport importlib.util\nimport ssl\nimport sys\nfrom pathlib import Path\n\nREPO = Path(__file__).resolve().parent.parent\nloader = importlib.machinery.SourceFileLoader(\"scalp_support\", str(REPO / \"scalp-support\"))\nspec = importlib.util.spec_from_loader(\"scalp_support\", loader)\nS = importlib.util.module_from_spec(spec)\nloader.exec_module(S)\n\nctx = S._tls()\ncas = ctx.cert_store_stats().get(\"x509_ca\", 0)\nsrc = (REPO / \"scalp-support\").read_text()\nok = (isinstance(ctx, ssl.SSLContext) and ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname\n      and cas > 0 and \"context=_tls()\" in src and \"CERT_NONE\" not in src and \"_create_unverified_context\" not in src)\nprint((\"  PASS\" if ok else \"  FAIL\") + \"  TC-LOGAG-0011 scalp-support verifies the portal's certificate with a CA bundle that \"\n      \"has roots even on python.org Python (certifi, else macOS's), hostname checked, verification never off\"\n      + (\"\" if ok else f\"  [cas={cas} verify={ctx.verify_mode} host={ctx.check_hostname}]\"))\nprint(f\"\\n{int(ok)} passed, {int(not ok)} failed\")\nsys.exit(0 if ok else 1)\n"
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
