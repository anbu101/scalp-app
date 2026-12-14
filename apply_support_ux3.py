#!/usr/bin/env python3
# =====================================================================
#  apply_support_ux3.py  —  fence SUPPORT_UX3_20261215   (on top of SUPPORT_UX2_20261215)
#
#  Anbu, 15 Dec 02:15 IST: "2 and 4 still have the same issue" after SUPPORT_UX2.
#   DEF-169  Settings tab: the page re-read the machine's settings on a timer (every 120 s) — the view flipped to
#            "Reading…" and came back with every section closed, so "All settings" could not be read. Now the machine
#            is asked only when there is no answer, the last one expired a while ago, or a change landed after it,
#            and while a re-read is on its way the cards stay on screen with a note. Read again still asks any time.
#   DEF-168  Logs tab (second look): the Day picked was lost on every full page load (after Read log, or a reload),
#            because the form always rendered its defaults. The form now keeps the last read — day, errors only,
#            pattern, time window, lines — as its defaults, so both the live refresh and the next read start from it.
#  Portal only. Tests TC-MONSRV-0117, 0118 (0106 and 0110 follow the sticky form).
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_support_ux3.py     (--rollback undoes)
# =====================================================================
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'SUPPORT_UX3_20261215'
PARENT = 'SUPPORT_UX2_20261215'
PARENT_FILE = 'monitor_server/pages.py'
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

SPANS = {
 "monitor_server/server.py": [
  [
   "def _settings_auto_ask(u: dict, d: dict, now: float, ask: bool = True):\n",
   "def _support_page(request: Request, u: dict, d: dict, tab: str, error: str = \"\", new_token: str = \"\", status: int = 200,\n",
   "def _settings_auto_ask(u: dict, d: dict, now: float, ask: bool = True):\n    \"\"\"── SUPPORT_UX3_20261215 ── (the newest settings answer to show, the newest change result, a fresh read on its way?)\n    The machine is asked only when there is no answer at all, the last one expired a while ago, or a change landed\n    after it — never on a timer, so the page being read stays put (DEF-169); Read again asks any time.\"\"\"\n    rows = [r for r in support.listing(d[\"key\"], [\"settings\"], limit=8) if not (r.get(\"args\") or {}).get(\"strategy\")]\n    pending = next((r for r in rows if r[\"status\"] == \"pending\"), None)\n    done = next((r for r in rows if r[\"status\"] == \"done\"), None)\n    sets = support.listing(d[\"key\"], [\"set\"], limit=1)\n    setres = sets[0] if sets else None\n    stale = done is None or bool(setres and setres[\"status\"] == \"done\"\n                                 and float(setres.get(\"result_at\") or 0) > float(done.get(\"result_at\") or 0))\n    expired_lately = bool(rows and rows[0][\"status\"] == \"expired\" and now - float(rows[0].get(\"created\") or 0) < 1200)\n    if (stale and pending is None and not expired_lately and ask and u[\"role\"] == \"admin\"\n            and int(d.get(\"support_on\", 1) if d.get(\"support_on\") is not None else 1)):\n        try:\n            pending = support.create(d[\"key\"], \"settings\", {}, u[\"username\"], via=\"portal\")\n            store.audit(u[\"username\"], \"support_ask\", f\"{d['key']} {pending['summary']} (auto)\")\n        except ValueError:\n            pass\n    if setres and setres[\"status\"] == \"done\" and now - float(setres.get(\"result_at\") or 0) > 600:\n        setres = None   # an old change is history, not news\n    if done is not None:\n        return done, setres, pending is not None\n    return pending or (rows[0] if rows else None), setres, False\n\n\n"
  ]
 ],
 "monitor_server/pages.py": [
  [
   "def _day_options(now: float) -> str:\n",
   "def _settings_view(key: str, csrf: str, act: str, sreq: Optional[Dict[str, Any]], setres: Optional[Dict[str, Any]], now: float) -> str:\n",
   "def _day_options(now: float, current: str = \"\") -> str:\n    from datetime import timedelta\n    today = datetime.fromtimestamp(now, IST).date()\n    sel = lambda v: \" selected\" if v == current else \"\"  # noqa: E731\n    opts = [f'<option value=\"\"{sel(\"\")}>Today</option>',\n            f'<option value=\"{(today - timedelta(days=1)).isoformat()}\"{sel((today - timedelta(days=1)).isoformat())}>Yesterday</option>']\n    listed = {\"\", (today - timedelta(days=1)).isoformat(), \"backend\"}\n    for i in range(2, 10):\n        day = today - timedelta(days=i)\n        listed.add(day.isoformat())\n        opts.append(f'<option value=\"{day.isoformat()}\"{sel(day.isoformat())}>{day.strftime(\"%a %d %b\")}</option>')\n    if current and current not in listed:   # an older day read before stays pickable\n        opts.append(f'<option value=\"{e(current)}\" selected>{e(current)}</option>')\n    opts.append(f'<option value=\"backend\"{sel(\"backend\")}>backend.log (the process log)</option>')\n    return \"\".join(opts)\n\n\ndef _logs_form(csrf: str, act: str, now: float, last: Optional[Dict[str, Any]] = None) -> str:\n    \"\"\"── SUPPORT_UX3_20261215 ── the form remembers the last read: its values are the defaults, so the live refresh\n    keeps them and the next read starts from them (DEF-168).\"\"\"\n    last = last or {}\n    day = str(last.get(\"day\") or \"\")\n    show = \"errors\" if last.get(\"errors\") else \"all\"\n    tail = str(last.get(\"tail\") or \"400\")\n    sel = lambda c: \" selected\" if c else \"\"  # noqa: E731\n\n    def quick(label, **fields):\n        hidden = \"\".join(f'<input type=\"hidden\" name=\"{k}\" value=\"{e(str(v))}\">' for k, v in fields.items())\n        return f'<form class=\"inline\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"logs\">{hidden}<button class=\"btn\">{label}</button></form>'\n    quicks = (quick(\"Errors today\", show=\"errors\") + quick(\"Last 400 lines today\", tail=\"400\")\n              + quick(\"Market open 09:15–09:30\", **{\"from\": \"09:15\", \"to\": \"09:30\"}) + quick(\"Errors yesterday\", day=\"yesterday\", show=\"errors\")\n              + quick(\"List log days\", list=\"1\"))\n    lines = \"\".join(f'<option value=\"{t}\"{sel(tail == t)}>{lbl}</option>' for t, lbl in ((\"100\", \"100\"), (\"400\", \"400\"), (\"1000\", \"1,000\"), (\"5000\", \"5,000\")))\n    return (f'<div class=\"box\"><h4>READ A LOG</h4><div class=\"pad\"><div class=\"quick\">{quicks}</div>'\n            f'<form class=\"filters keep\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"logs\">'\n            f'<label>Day<select name=\"day\">{_day_options(now, day)}</select></label>'\n            f'<label>Show<select name=\"show\"><option value=\"all\"{sel(show == \"all\")}>All lines</option><option value=\"errors\"{sel(show == \"errors\")}>Errors only</option></select></label>'\n            f'<label class=\"wide\">Containing (optional, regex, any case)<input name=\"grep\" value=\"{e(str(last.get(\"grep\") or \"\"))}\" placeholder=\"VET · GTT · order 2512\" maxlength=\"200\"></label>'\n            f'<label>From<input name=\"from\" type=\"time\" step=\"60\" value=\"{e(str(last.get(\"from\") or \"\"))}\"></label>'\n            f'<label>To<input name=\"to\" type=\"time\" step=\"60\" value=\"{e(str(last.get(\"to\") or \"\"))}\"></label>'\n            f'<label>Lines<select name=\"tail\">{lines}</select></label>'\n            '<button class=\"p\">Read log</button></form>'\n            '<p class=\"muted small\">The newest matching lines are shown (up to the count chosen), newest at the bottom; error lines in red. '\n            'The form keeps your last read.</p></div></div>')\n\n\n"
  ]
 ]
}

EDITS = {
 "monitor_server/server.py": [
  [
   "        sreq, setres = _settings_auto_ask(u, d, now, ask=auto)\n",
   "        sreq, setres, refreshing = _settings_auto_ask(u, d, now, ask=auto)   # ── SUPPORT_UX3_20261215 ──\n",
   1
  ],
  [
   "    sreq = setres = None\n",
   "    sreq = setres = None\n    refreshing = False\n",
   1
  ],
  [
   "                              sreq=sreq, setres=setres)\n",
   "                              sreq=sreq, setres=setres, refreshing=refreshing)\n",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "def _settings_view(key: str, csrf: str, act: str, sreq: Optional[Dict[str, Any]], setres: Optional[Dict[str, Any]], now: float) -> str:\n",
   "def _settings_view(key: str, csrf: str, act: str, sreq: Optional[Dict[str, Any]], setres: Optional[Dict[str, Any]], now: float,\n                   refreshing: bool = False) -> str:\n",
   1
  ],
  [
   "            f'<form class=\"inline\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"settings\"><button class=\"btn\">Read again</button></form>'\n            '</div></div>')\n",
   "            f'<form class=\"inline\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"settings\"><button class=\"btn\">Read again</button></form>'\n            '</div>'\n            + ('<div class=\"pad\"><div class=\"warnbox\">⏳ reading the settings again from the machine (after a change; it answers within 5–30 s) — '\n               'what is shown is the copy from before</div></div>' if refreshing else '')   # ── SUPPORT_UX3_20261215 ──\n            + '</div>')\n",
   1
  ],
  [
   "                 partial: bool = False, error: str = \"\", new_token: str = \"\", devs=(), sreq=None, setres=None) -> str:\n",
   "                 partial: bool = False, error: str = \"\", new_token: str = \"\", devs=(), sreq=None, setres=None, refreshing=False) -> str:\n",
   1
  ],
  [
   "        form = _logs_form(csrf, act, now)\n",
   "        last = next((r.get(\"args\") for r in reqs if r.get(\"kind\") == \"logs\" and not (r.get(\"args\") or {}).get(\"list\")), None)\n        form = _logs_form(csrf, act, now, last)\n",
   1
  ],
  [
   "        results = _settings_view(key, csrf, act, sreq, setres, now)\n",
   "        results = _settings_view(key, csrf, act, sreq, setres, now, refreshing)\n",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "      'name=\"tail\"' in logs106 and '<option value=\"400\" selected>' in logs106 and \"n[i].value!==n[i].defaultValue\" in js106",
   "      'name=\"tail\"' in logs106 and 'selected>' in logs106 and \"n[i].value!==n[i].defaultValue\" in js106",
   1
  ],
  [
   "and \"List log days\" in page108 and '<option value=\"400\" selected>' in page108",
   "and \"List log days\" in page108 and 'name=\"tail\"' in page108",
   1
  ],
  [
   "uv.should_exit = True\n",
   "# ── SUPPORT_UX3_20261215 (DEF-169, DEF-168 second look): the Settings tab is never re-read on a timer, a re-read after a change keeps the cards on screen; the Logs form keeps the last read ──\nchg117 = admin.post(\"/machine/KEY-RAVI/support/ask\", data={\"csrf\": sup_csrf, \"kind\": \"set\", \"strategy\": \"VET_V1\", \"path\": \"quantity.lots\", \"value\": \"4\"})\nfor q in ingest2(\"KEY-RAVI\", \"HW-RAVI\").json().get(\"support\") or []:\n    if q[\"kind\"] == \"set\":\n        ingest2(\"KEY-RAVI\", \"HW-RAVI\", support_results=[{\"id\": q[\"id\"], \"ok\": True, \"data\": {\"setting\": \"VET_V1.quantity.lots\", \"before\": 3, \"after\": 4}}])\ns117 = admin.get(\"/machine/KEY-RAVI/support?tab=settings\").text\npend117 = [q for q in (ingest2(\"KEY-RAVI\", \"HW-RAVI\").json().get(\"support\") or []) if q[\"kind\"] == \"settings\"]\ns117b = admin.get(\"/machine/KEY-RAVI/support?tab=settings\").text\npend117b = [q for q in (ingest2(\"KEY-RAVI\", \"HW-RAVI\").json().get(\"support\") or []) if q[\"kind\"] == \"settings\"]\nfor q in pend117:\n    ingest2(\"KEY-RAVI\", \"HW-RAVI\", support_results=[{\"id\": q[\"id\"], \"ok\": True, \"data\": sdata}])\ns117c = admin.get(\"/machine/KEY-RAVI/support?tab=settings\").text\ncheck(\"TC-MONSRV-0117 after a change the settings are read again, but the cards you are looking at stay on screen with a \"\n      \"'reading again' note until the fresh answer lands (no flip to 'Reading…', so an open section is not lost); the re-read \"\n      \"is asked once (a later ingest re-sends the same one), and a copy is never re-read on a timer\",\n      chg117.status_code == 303 and \"VET_V1 · Velvet\" in s117 and \"reading the settings again\" in s117 and \"3 → <b>4</b>\" in s117\n      and len(pend117) == 1 and {q[\"id\"] for q in pend117b} <= {q[\"id\"] for q in pend117} and \"reading the settings again\" in s117b\n      and \"reading the settings again\" not in s117c and \"VET_V1 · Velvet\" in s117c, (len(pend117), len(pend117b)))\n\nq118 = admin.post(\"/machine/KEY-RAVI/support/ask\", data={\"csrf\": sup_csrf, \"kind\": \"logs\", \"day\": \"yesterday\", \"show\": \"errors\",\n                                                         \"grep\": \"VET\", \"from\": \"09:15\", \"to\": \"09:30\", \"tail\": \"1000\"})\nl118 = admin.get(\"/machine/KEY-RAVI/support?tab=logs\").text\nfor q in ingest2(\"KEY-RAVI\", \"HW-RAVI\").json().get(\"support\") or []:\n    ingest2(\"KEY-RAVI\", \"HW-RAVI\", support_results=[{\"id\": q[\"id\"], \"ok\": True, \"data\": {\"file\": \"x.log\", \"lines\": [], \"total_lines\": 0, \"matched\": 0}}])\ncheck(\"TC-MONSRV-0118 the Logs form keeps the last read as its defaults (day, errors only, pattern, time window, lines), so \"\n      \"the live refresh leaves them and the next read starts from them\",\n      q118.status_code == 303 and f'<option value=\"{yday}\" selected>' in l118 and '<option value=\"errors\" selected>' in l118\n      and 'name=\"grep\" value=\"VET\"' in l118 and 'name=\"from\" type=\"time\" step=\"60\" value=\"09:15\"' in l118\n      and 'name=\"to\" type=\"time\" step=\"60\" value=\"09:30\"' in l118 and '<option value=\"1000\" selected>' in l118, None)\n\n\nuv.should_exit = True\n",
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
