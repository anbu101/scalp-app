#!/usr/bin/env python3
"""SUPPORT_TOKEN_STAYS_20261215 — DEF-177: a new support token vanished from the page before it could be copied.

machine → Support → Actions → new token shows the token once, but the page live-refreshes every few seconds and the
refresh redrew it without the token. The page that shows a new token no longer live-refreshes; the token stays until
you leave the page. Test monitor_server/test_support_token_page.py (TC-LOGAG-0012).
Usage: python3 apply_support_token_stays.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'SUPPORT_TOKEN_STAYS_20261215'
PARENT = 'LOG_AGENT_20261215'
PARENT_FILE = 'monitor_server/pages.py'
TESTS = [
 [
  ".",
  [
   "python3",
   "monitor_server/test_support_token_page.py"
  ]
 ],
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
 "monitor_server/pages.py": [
  [
   "    return layout(f\"Support · {d['label']}\", body, user, \"/support\", live=True, badge=badge, partial=partial)\n",
   "    # ── SUPPORT_TOKEN_STAYS_20261215 ── (DEF-177) the page showing a new token (shown once) must not live-refresh: the refresh redrew it without the token within seconds\n    return layout(f\"Support · {d['label']}\", body, user, \"/support\", live=not new_token, badge=badge, partial=partial)\n",
   1
  ]
 ]
}

NEW_FILES = {
 "monitor_server/test_support_token_page.py": "# monitor_server/test_support_token_page.py — ── SUPPORT_TOKEN_STAYS_20261215 ── (DEF-177) TC-LOGAG-0012\n# A new personal admin token is shown once on machine → Support → Actions. The page used\n# to live-refresh within seconds and redraw itself without the token, so it could not be\n# copied. The page that shows a new token must not live-refresh; the normal Actions page\n# still does. Real FastAPI app under uvicorn, throw-away databases.\n#   python3 monitor_server/test_support_token_page.py\nimport os\nimport re\nimport socket\nimport sqlite3\nimport sys\nimport tempfile\nimport threading\nimport time\nfrom pathlib import Path\n\nHERE = Path(__file__).resolve().parent\nTMP = Path(tempfile.mkdtemp(prefix=\"tokpage_\"))\n(TMP / \"secrets\").mkdir()\nos.environ.update(MONSRV_DB=str(TMP / \"monitor.db\"), MONSRV_LICENSE_DB=str(TMP / \"licenses.db\"),\n                  MONSRV_SECRETS_DIR=str(TMP / \"secrets\"), MONSRV_LICENSE_TELEGRAM=str(TMP / \"tg.json\"),\n                  MONSRV_INSECURE_COOKIE=\"1\", MONSRV_NO_WATCHER=\"1\", MONSRV_LATEST_URLS=\"\", MONSRV_NEW_MACHINES=\"auto\")\nsys.path.insert(0, str(HERE))\nwith sqlite3.connect(TMP / \"licenses.db\") as c:\n    c.execute(\"CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)\")\n    c.execute(\"INSERT INTO licenses VALUES ('KEY-RAVI', 'Ravi VPS', 'STANDARD', 'HW-RAVI', 0)\")\n\nimport httpx      # noqa: E402\nimport uvicorn    # noqa: E402\nimport auth       # noqa: E402\nimport relay      # noqa: E402\nimport server     # noqa: E402\nimport support    # noqa: E402\n\nrelay._ensure_worker = lambda: None\ns = socket.socket(); s.bind((\"127.0.0.1\", 0)); PORT = s.getsockname()[1]; s.close()\nuv = uvicorn.Server(uvicorn.Config(server.app, host=\"127.0.0.1\", port=PORT, log_level=\"warning\"))\nthreading.Thread(target=uv.run, daemon=True).start()\nfor _ in range(100):\n    if uv.started:\n        break\n    time.sleep(0.05)\nBASE = f\"http://127.0.0.1:{PORT}\"\nhttpx.post(BASE + \"/api/v1/ingest\", json={\"key\": \"KEY-RAVI\", \"machine_id\": \"HW-RAVI\", \"app_version\": \"12.0.72\",\n                                          \"epoch\": \"E1\", \"events\": []})\nsec = auth.add_user(\"anbu\", \"admin-pass-12345\", \"admin\")\nsess = auth.login(\"anbu\", \"admin-pass-12345\", auth.totp_at(sec, int(time.time() // 30)), \"127.0.0.1\")\nweb = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)\nweb.cookies.set(auth.COOKIE, sess[\"token\"])\ncsrf = auth.session(sess[\"token\"])[\"csrf\"]\n\nplain = web.get(\"/machine/KEY-RAVI/support?tab=actions\").text\nmade = web.post(\"/machine/KEY-RAVI/support/token\", data={\"csrf\": csrf, \"action\": \"new\", \"label\": \"nightly\"})\ntok = re.search(r\"(sst_[A-Za-z0-9_-]{20,})\", made.text)\nok = (made.status_code == 200 and tok is not None and support.check_token(tok.group(1)) is not None\n      and \"<main data-live\" not in made.text and \"<main>\" in made.text and \"<main data-live\" in plain)\nprint((\"  PASS\" if ok else \"  FAIL\") + \"  TC-LOGAG-0012 the page that shows a new support token once does not live-refresh \"\n      \"(the token stays until you leave the page); the normal Actions page still refreshes\"\n      + (\"\" if ok else f\"  [{made.status_code} tok={bool(tok)} live_in_made={'<main data-live' in made.text} live_in_plain={'<main data-live' in plain}]\"))\nuv.should_exit = True\nprint(f\"\\n{int(ok)} passed, {int(not ok)} failed\")\nsys.exit(0 if ok else 1)\n"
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
