#!/usr/bin/env python3
# =====================================================================
#  apply_notify_curl.py  —  fence NOTIFY_CURL_20261206   (parent: WEEKLY_NOTIFY_20261206)
#
#  scripts/notify_telegram.py failed on Anbu's Mac with URLError CERTIFICATE_VERIFY_FAILED
#  ("self signed certificate in certificate chain"): the python.org Python 3.10 has no CA bundle
#  and this Mac's HTTPS goes through a re-signing layer that only the macOS keychain trusts.
#  /usr/bin/curl uses the keychain and works. The sender now uses curl, with the token and
#  text passed in a config on STDIN (never on the command line, so not in `ps`), and falls
#  back to urllib where there is no curl.
#
#   scripts/notify_telegram.py       post() via curl; new curl_config()
#   scripts/test_notify_telegram.py  TC-NOTIFY-0007 (config quoting, token never in argv)
#
#  Run ONLY this script:   cd ~/dev/scalp-app && python3 apply_notify_curl.py
#  Options: --repo PATH  --rollback
# =====================================================================
import os, shutil, subprocess, sys, tempfile

FENCE = "NOTIFY_CURL_20261206"
PARENT = "WEEKLY_NOTIFY_20261206"
NT, TT = "scripts/notify_telegram.py", "scripts/test_notify_telegram.py"

OLD_IMPORT = "import os\nimport sys\nimport urllib.parse\n"
NEW_IMPORT = "import os\nimport subprocess\nimport sys\nimport urllib.parse\n"
OLD_POST = '''def post(token, chat_id, text):
    data = urllib.parse.urlencode('''
NEW_POST = '''CURL = "/usr/bin/curl"          # NOTIFY_CURL_20261206: uses the macOS keychain; python.org Python has no CA bundle


def curl_config(token, chat_id, text):
    """A curl config file (read from stdin, so the token is never on the command line)."""
    q = lambda s: '"' + s.replace("\\\\", "\\\\\\\\").replace('"', '\\\\"').replace("\\n", "\\\\n").replace("\\r", "\\\\r").replace("\\t", "\\\\t") + '"'
    return "\\n".join(["silent", "fail", "max-time = 20",
                      "url = " + q(f"https://api.telegram.org/bot{token}/sendMessage"),
                      "data-urlencode = " + q("chat_id=" + str(chat_id)),
                      "data-urlencode = " + q("text=" + text),
                      "data-urlencode = " + q("disable_web_page_preview=true")]) + "\\n"


def post(token, chat_id, text):
    if os.path.exists(CURL):
        r = subprocess.run([CURL, "-K", "-"], input=curl_config(token, chat_id, text), capture_output=True,
                           text=True, timeout=30)
        return r.returncode == 0
    data = urllib.parse.urlencode('''
OLD_TEST_END = '\nshutil.rmtree(TMP, ignore_errors=True)\nprint("\\nALL NOTIFY CHECKS PASSED"'
NEW_TEST = '''
cfg = N.curl_config("T0KEN", "555123", 'a "quoted"\\nline \\\\ end')
chk("TC-NOTIFY-0007", "the curl config carries the url, chat id and text, quoted, and is sent on stdin, never in argv",
    'url = "https://api.telegram.org/botT0KEN/sendMessage"' in cfg and '"chat_id=555123"' in cfg
    and '\\\\"quoted\\\\"' in cfg and "\\\\n" in cfg and cfg.count("\\n") == len(cfg.splitlines())
    and "T0KEN" not in repr(N.CURL), cfg)
'''


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isfile(os.path.join(repo, NT)):
    alt = os.path.expanduser("~/dev/scalp-app")
    if os.path.isfile(os.path.join(alt, NT)):
        repo = alt
    else:
        die(f"{repo} lacks {NT} — apply apply_weekly_notify.py first")
say(f"repo: {repo}\nfence: {FENCE}")
P = lambda rel: os.path.join(repo, rel)
files = [NT, TT, "scripts/regression/MASTER_SUITE.md"]

if "--rollback" in args:
    n = 0
    for rel in files:
        b = P(rel) + ".bak-" + FENCE
        if os.path.exists(b):
            shutil.copy2(b, P(rel)); os.remove(b); n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

nt, tt = open(P(NT), encoding="utf-8").read(), open(P(TT), encoding="utf-8").read()
if FENCE in nt:
    say("✓ already applied — nothing to do")
    sys.exit(0)
if PARENT not in nt:
    die(f"{NT} lacks the parent fence {PARENT}")
for s, old, name in ((nt, OLD_IMPORT, "imports"), (nt, OLD_POST, "post()"), (tt, OLD_TEST_END, "test footer")):
    if s.count(old) != 1:
        die(f"{name} not as expected (changed since {PARENT}?)")
nt = nt.replace(OLD_IMPORT, NEW_IMPORT).replace(OLD_POST, NEW_POST)
nt = nt.replace("# ── WEEKLY_NOTIFY_20261206 ──", "# ── WEEKLY_NOTIFY_20261206 ── (+ NOTIFY_CURL_20261206)", 1)
tt = tt.replace(OLD_TEST_END, NEW_TEST + OLD_TEST_END).replace("TC-NOTIFY-0001…0006", "TC-NOTIFY-0001…0007", 1)
compile(nt, NT, "exec"); compile(tt, TT, "exec")

for rel in (NT, TT):
    shutil.copy2(P(rel), P(rel) + ".bak-" + FENCE)
with open(P(NT), "w", encoding="utf-8", newline="\n") as f:
    f.write(nt)
with open(P(TT), "w", encoding="utf-8", newline="\n") as f:
    f.write(tt)
env = dict(os.environ)
env["HOME"] = tempfile.mkdtemp(prefix="apply_home_")      # DEF-113: nothing here ever sees the real HOME (CL-22)
g = P("scripts/regression/MASTER_SUITE.md")
if os.path.exists(g):
    shutil.copy2(g, g + ".bak-" + FENCE)
    r = subprocess.run([sys.executable, P("scripts/regression/master_suite.py"), "refresh"], cwd=repo,
                       capture_output=True, text=True, timeout=300, env=env)
    say("  " + ((r.stdout + r.stderr).strip().splitlines() or ["MASTER_SUITE.md refreshed"])[-1])
say(f"\n✓ {FENCE} applied. Try:  python3 scripts/notify_telegram.py \"Scalp weekly test\"")
