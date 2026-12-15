#!/usr/bin/env python3
"""PORTAL_ROLE_20261215 — Fleet Monitor portal users: change an account's role (viewer ↔ admin) from the License Admin
page, without Remove + a new invite (TD-229; Anbu 15 Dec wanted Dhivakar made admin). Each user row gets "Make admin" or
"Make viewer" (asks first); the license server forwards it as action make_admin / make_viewer to the monitor's
/internal/users/<name>/<action>, and accounts.set_role changes the role at once — password, authenticator and sessions
untouched (the session reads the role on every page), audited. Refused: demoting the last active admin; an unknown
user → 404. Tests: TC-MONSRV-0131, TC-LICPU-0014.
Usage: python3 apply_portal_role.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'PORTAL_ROLE_20261215'
PARENT = 'PORTAL_USERS_ADMIN_20261127'
PARENT_FILE = 'license_server/admin_ui.html'
TESTS = [["monitor_server", ["python3", "test_monitor_server.py"]], ["license_server", ["python3", "test_portal_users.py"]]]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "monitor_server/accounts.py": [
  [
   "  set_disabled / unlock / remove / cancel_invite\n",
   "  set_disabled / unlock / remove / cancel_invite\n  set_role(username, role, by)   viewer ↔ admin in place (refused if no active admin would be left)   ── PORTAL_ROLE_20261215 ──\n",
   1
  ],
  [
   "def remove(username: str, by: str = \"admin\") -> bool:",
   "def set_role(username: str, role: str, by: str = \"admin\") -> Union[bool, str]:\n    \"\"\"── PORTAL_ROLE_20261215 ── (TD-229) viewer ↔ admin for an existing account. Takes effect on their next page (the\n    session reads the role from users every time); password, authenticator and sessions stay. False = no such account;\n    a string = refused (bad role, or it would leave no active admin).\"\"\"\n    if role not in (\"viewer\", \"admin\"):\n        return \"Role must be viewer or admin.\"\n    with store.conn() as c:\n        r = c.execute(\"SELECT role FROM users WHERE username=?\", (username,)).fetchone()\n        if r is None:\n            return False\n        if r[\"role\"] == role:\n            return True\n        if role == \"viewer\" and not c.execute(\n                \"SELECT COUNT(*) FROM users WHERE role='admin' AND disabled=0 AND username<>?\", (username,)).fetchone()[0]:\n            return f\"{username} is the last active admin — make someone else admin first.\"\n        c.execute(\"UPDATE users SET role=? WHERE username=?\", (role, username))\n    store.audit(by, \"role\", f\"{username} → {role}\")\n    return True\n\n\ndef remove(username: str, by: str = \"admin\") -> bool:",
   1
  ]
 ],
 "monitor_server/server.py": [
  [
   "  POST /internal/users/{name}/{action}    reset | disable | enable | unlock | remove | cancel_invite\n",
   "  POST /internal/users/{name}/{action}    reset | disable | enable | unlock | remove | cancel_invite\n                                         | make_admin | make_viewer   ── PORTAL_ROLE_20261215 ── role in place\n",
   1
  ],
  [
   "    fn = {\"disable\": lambda: accounts.set_disabled(name, True, by),",
   "    # ── PORTAL_ROLE_20261215 ── (TD-229) viewer ↔ admin in place\n    if action in (\"make_admin\", \"make_viewer\"):\n        out = accounts.set_role(name, action[len(\"make_\"):], by)\n        if isinstance(out, str):\n            return JSONResponse({\"ok\": False, \"error\": out}, status_code=400)\n        if not out:\n            return JSONResponse({\"ok\": False, \"error\": f\"nothing to {action} for {name}\"}, status_code=404)\n        return {\"ok\": True}\n    fn = {\"disable\": lambda: accounts.set_disabled(name, True, by),",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "\n\nuv.should_exit = True\n",
   "\n# ── PORTAL_ROLE_20261215 (TD-229): viewer ↔ admin in place, from the License Admin page's Make admin / Make viewer ──\nck131 = viewer.cookies.get(auth.COOKIE)\nr131a = api.post(\"/internal/users/ravi/make_admin\", headers=IH)\nrole_live = (auth.session(ck131) or {}).get(\"role\")\nlst131 = [x for x in api.get(\"/internal/users\", headers=IH).json()[\"users\"] if x[\"username\"] == \"ravi\"][0][\"role\"]\nr131b = api.post(\"/internal/users/ravi/make_viewer\", headers=IH)\nrole_back = (auth.session(ck131) or {}).get(\"role\")\nr131c = api.post(\"/internal/users/nobody131/make_admin\", headers=IH)\nwith store.conn() as c:\n    aud131 = [r[\"detail\"] for r in c.execute(\"SELECT detail FROM audit WHERE action='role' ORDER BY ts\")]\n    admins131 = [r[\"username\"] for r in c.execute(\"SELECT username FROM users WHERE role='admin' AND disabled=0 ORDER BY username\")]\nfor a in admins131[1:]:\n    accounts.set_role(a, \"viewer\", \"test\")\nlast131 = api.post(f\"/internal/users/{admins131[0]}/make_viewer\", headers=IH)\nstill131 = auth.get_user(admins131[0])[\"role\"]\nfor a in admins131[1:]:\n    accounts.set_role(a, \"admin\", \"test\")\ncheck(\"TC-MONSRV-0131 Make admin / Make viewer change a portal account's role in place: the user's live session sees the \"\n      \"new role at once (no new password or authenticator), the list shows it, each change is audited; an unknown user → \"\n      \"404; demoting the last active admin is refused (400) and nothing changes\",\n      r131a.status_code == 200 and role_live == \"admin\" and lst131 == \"admin\" and r131b.status_code == 200\n      and role_back == \"viewer\" and r131c.status_code == 404 and aud131[-2:] == [\"ravi → admin\", \"ravi → viewer\"]\n      and len(admins131) >= 1 and last131.status_code == 400 and \"last active admin\" in last131.text and still131 == \"admin\",\n      (r131a.text, role_live, lst131, r131b.text, role_back, r131c.status_code, aud131[-2:], admins131, last131.text, still131))\n\n\nuv.should_exit = True\n",
   1
  ]
 ],
 "license_server/portal_users.py": [
  [
   "ACTIONS = (\"reset\", \"disable\", \"enable\", \"unlock\", \"remove\", \"cancel_invite\")",
   "ACTIONS = (\"reset\", \"disable\", \"enable\", \"unlock\", \"remove\", \"cancel_invite\",\n           \"make_admin\", \"make_viewer\")   # ── PORTAL_ROLE_20261215 ── role in place (TD-229)",
   1
  ]
 ],
 "license_server/server.py": [
  [
   "POST /admin/portal/action    {username, action: reset|disable|enable|unlock|remove|cancel_invite}\n",
   "POST /admin/portal/action    {username, action: reset|disable|enable|unlock|remove|cancel_invite|make_admin|make_viewer}   ── PORTAL_ROLE_20261215 ──\n",
   1
  ]
 ],
 "license_server/admin_ui.html": [
  [
   "      acts.push(puBtn(\"Remove\", u.username, \"remove\", \"danger\"));",
   "      acts.push(u.role === \"admin\" ? puBtn(\"Make viewer\", u.username, \"make_viewer\")      // ── PORTAL_ROLE_20261215 ──\n                                   : puBtn(\"Make admin\", u.username, \"make_admin\"));\n      acts.push(puBtn(\"Remove\", u.username, \"remove\", \"danger\"));",
   1
  ],
  [
   "                cancel_invite: `Cancel the invite for ${user}? The link stops working.` }[action];",
   "                cancel_invite: `Cancel the invite for ${user}? The link stops working.`,\n                make_admin: `Make ${user} an admin? They can then pause / resume installs and use the support door. Their sign-in stays.`,   // ── PORTAL_ROLE_20261215 ──\n                make_viewer: `Make ${user} a viewer? They keep their sign-in but lose admin actions at once.` }[action];",
   1
  ]
 ],
 "license_server/test_portal_users.py": [
  [
   "# ── FLEET_ADMIN_IN_LICENSE_20261130 ── TC-LICPU-0013\n",
   "# ── FLEET_ADMIN_IN_LICENSE_20261130 ── TC-LICPU-0013\n# ── PORTAL_ROLE_20261215 ── TC-LICPU-0014\n",
   1
  ],
  [
   "      (rel, ena, both, none_, SEEN[n1:]))\nmon.shutdown()\n",
   "      (rel, ena, both, none_, SEEN[n1:]))\n\n# ── PORTAL_ROLE_20261215 ── (TD-229) Make admin / Make viewer\nn2 = len(SEEN)\nmk = [status_of(lambda a=a: server.admin_portal_action(server.PortalActionRequest(username=\"Dhivakar_Arunachalam\", action=a),\n                                                       x_admin_secret=A)) for a in (\"make_admin\", \"make_viewer\")]\nui14 = (HERE / \"admin_ui.html\").read_text()\ncheck(\"TC-LICPU-0014 License Admin forwards Make admin / Make viewer to the monitor (/internal/users/<name>/make_admin|\"\n      \"make_viewer); each user row shows the one that applies, and it asks first (TD-229)\",\n      [c for c, _ in mk] == [200, 200] and [x[\"path\"] for x in SEEN[n2:]] ==\n      [\"/internal/users/dhivakar_arunachalam/make_admin\", \"/internal/users/dhivakar_arunachalam/make_viewer\"]\n      and 'puBtn(\"Make viewer\", u.username, \"make_viewer\")' in ui14 and 'puBtn(\"Make admin\", u.username, \"make_admin\")' in ui14\n      and \"make_admin: `Make ${user} an admin?\" in ui14 and \"make_viewer: `Make ${user} a viewer?\" in ui14, (mk, SEEN[n2:]))\nmon.shutdown()\n",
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
