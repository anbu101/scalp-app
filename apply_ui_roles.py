#!/usr/bin/env python3
"""UI_ROLES_20261215 — follow-up to the phone check (TD-233).

Analytics: a loss now shows its minus sign (a loss was a bare red number). Settings: the unused Debug button is gone; on a phone the
standard (lots-only) Settings stacks each label above its control and the account box stays inside the card.
New tests lock in that admin or standard view comes from the licence alone — the same in the desktop window, a
browser, or a phone over Tailscale: frontend/scripts/test_standard_view.mjs (TC-PHONE-0004..0006, 0010),
backend/app/license/test_ui_level_rule.py (TC-PHONE-0007..0009); TC-PHONE-0010 covers the standard Settings on a phone.
Usage: python3 apply_ui_roles.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'UI_ROLES_20261215'
PARENT = 'PHONE_FIT_20261215'
PARENT_FILE = 'frontend/src/App.jsx'
TESTS = [
 [
  ".",
  [
   "node",
   "frontend/scripts/test_standard_view.mjs"
  ]
 ],
 [
  "backend",
  [
   "env",
   "PYTHONPATH=.",
   "python3",
   "app/license/test_ui_level_rule.py"
  ]
 ],
 [
  ".",
  [
   "node",
   "frontend/scripts/test_phone_fit.mjs"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "frontend/src/pages/LotsOnlySettings.jsx": [
  [
   "function Field({ label: lbl, helper, children }) {\n  return (\n    <div style={{\n      display: \"flex\", alignItems: \"flex-start\", gap: spacing.lg,\n      padding: `${spacing.md}px 0`,\n      borderBottom: `1px solid ${colors.border.dark}`,\n    }}>\n      <div style={{ width: LABEL_W, flexShrink: 0 }}>",
   "function Field({ label: lbl, helper, children }) {\n  const isMobile = useIsMobile();   // ── UI_ROLES_20261215 ── on a phone the label sits above its control (the 160 px label column cut LIVE off)\n  return (\n    <div style={{\n      display: \"flex\", flexDirection: isMobile ? \"column\" : \"row\",\n      alignItems: isMobile ? \"stretch\" : \"flex-start\", gap: isMobile ? spacing.sm : spacing.lg,\n      padding: `${spacing.md}px 0`,\n      borderBottom: `1px solid ${colors.border.dark}`,\n    }}>\n      <div style={{ width: isMobile ? \"auto\" : LABEL_W, flexShrink: 0 }}>",
   1
  ]
 ],
 "frontend/src/components/AccountSelector.jsx": [
  [
   "const selectStyle = {\n  padding: \"6px 10px\", borderRadius: 6, fontSize: 13,",
   "const selectStyle = {\n  maxWidth: \"100%\",   // ── UI_ROLES_20261215 ── the longest option made it wider than a phone card\n  padding: \"6px 10px\", borderRadius: 6, fontSize: 13,",
   1
  ]
 ],
 "frontend/src/pages/Analytics.jsx": [
  [
   "function fmtInr(v) {\n  if (v == null) return \"—\";\n  const abs = Math.abs(Math.round(v));\n  return `₹${abs.toLocaleString(\"en-IN\")}`;\n}\n",
   "function fmtInr(v) {\n  if (v == null) return \"—\";\n  const abs = Math.abs(Math.round(v));\n  // ── UI_ROLES_20261215 ── a loss carries its minus (callers add only \"+\" for a profit; before, a loss was a bare red number)\n  return `${Math.round(v) < 0 ? \"−\" : \"\"}₹${abs.toLocaleString(\"en-IN\")}`;\n}\n",
   1
  ]
 ],
 "frontend/src/pages/Settings.jsx": [
  [
   "import DebugPanel from \"../components/DebugPanel\";   // ── DASH_TIDY_20261126 ── admin Settings only\n",
   "// ── UI_ROLES_20261215 ── the Debug button (components/DebugPanel) is no longer shown — unused\n",
   1
  ],
  [
   "      {/* ── DASH_TIDY_20261126 ── moved from the Dashboard; AdminSettings renders for admin licences only */}\n      <DebugPanel />\n",
   "      {/* ── UI_ROLES_20261215 ── the Debug button was removed (unused) */}\n",
   1
  ]
 ],
 "frontend/uitest/test_ui_debug_menu.py": [
  [
   "    ctx, pg = open_app(b, path=\"#/settings\")\n    wait_for(lambda: pills(pg) == 1)\n    n = pills(pg)\n    opened = False\n    if n == 1:\n        pg.locator(\"[data-testid=debug-open]\").click()\n        opened = wait_for(lambda: pg.get_by_text(\"Debug Tools\").first.is_visible(), 5)\n    check(\"TC-DBG-0004\", n == 1 and opened, f\"admin Settings: one Debug pill ({n}); clicking it opens Debug Tools ({opened})\")\n",
   "    ctx, pg = open_app(b, path=\"#/settings\")   # ── UI_ROLES_20261215 ── the Debug pill was removed (unused)\n    time.sleep(2.0)\n    check(\"TC-DBG-0004\", pills(pg) == 0, f\"admin Settings: no Debug pill ({pills(pg)})\")\n",
   1
  ]
 ]
}

NEW_FILES = {
 "frontend/scripts/test_standard_view.mjs": "// UI_ROLES_20261215 — TD-233 follow-up. Run: node frontend/scripts/test_standard_view.mjs\n// Admin users (Anbu, Dhivakar) see everything; every other user is a standard user who sees a limited view on every\n// page. The licence alone decides it — the same in the desktop window, a browser on the computer, or a phone over\n// Tailscale. These checks keep it that way.\nimport { readFileSync, readdirSync, statSync } from \"node:fs\";\nimport { dirname, join } from \"node:path\";\nimport { fileURLToPath } from \"node:url\";\nconst SRC = join(dirname(fileURLToPath(import.meta.url)), \"..\", \"src\");\nconst read = (p) => readFileSync(join(SRC, p), \"utf8\");\nlet pass = 0, fail = 0;\nconst tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); }\n  catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };\nconst ok = (c, m) => { if (!c) throw new Error(m); };\nconst walk = (d) => readdirSync(d).flatMap((n) => { const p = join(d, n);\n  return statSync(p).isDirectory() ? walk(p) : (/\\.(jsx?|mjs)$/.test(n) ? [p] : []); });\n\ntc(\"TC-PHONE-0004\", \"Analytics shows a loss with a minus sign, a profit without one\", () => {\n  const an = read(\"pages/Analytics.jsx\");\n  const m = an.match(/function fmtInr\\(v\\) \\{[\\s\\S]*?\\n\\}/);\n  ok(m, \"fmtInr not found\");\n  const fmtInr = new Function(`${m[0]}; return fmtInr;`)();\n  ok(fmtInr(-1189) === \"−₹1,189\", `loss: ${fmtInr(-1189)}`);\n  ok(fmtInr(1024) === \"₹1,024\", `profit: ${fmtInr(1024)}`);\n  ok(fmtInr(-0.3) === \"₹0\", `rounds to zero: ${fmtInr(-0.3)}`);\n  ok(fmtInr(null) === \"—\", \"missing value\");\n  ok(!/-\\{fmtInr\\((?!Math\\.abs)/.test(an), \"a caller adds its own minus to a signed value\");\n});\ntc(\"TC-PHONE-0005\", \"The Debug button is gone from Settings\", () => {\n  const st = read(\"pages/Settings.jsx\");\n  ok(!/<DebugPanel\\s*\\/>/.test(st) && !/import DebugPanel/.test(st), \"Settings still mounts DebugPanel\");\n  const users = walk(SRC).filter((p) => /<DebugPanel[\\s/>]/.test(readFileSync(p, \"utf8\")));\n  ok(users.length === 0, `still mounted in ${users.join(\", \")}`);\n});\ntc(\"TC-PHONE-0006\", \"Admin or standard view comes from the licence alone, never from how the app is reached\", () => {\n  const h = read(\"hooks/useEntitlements.js\");\n  ok(h.includes('const isAdminUi = license?.ui_level === \"admin\";'), \"isAdminUi is no longer licence ui_level === admin\");\n  const bad = [];\n  for (const p of walk(SRC)) {\n    readFileSync(p, \"utf8\").split(\"\\n\").forEach((line, i) => {\n      if (/isAdminUi|ui_level/.test(line) && /hostname|ts\\.net|location\\.|__TAURI__|localStorage|sessionStorage|searchParams/.test(line))\n        bad.push(`${p.slice(SRC.length + 1)}:${i + 1}`);\n    });\n  }\n  ok(bad.length === 0, `admin decided from the address or storage: ${bad.join(\", \")}`);\n  const app = read(\"App.jsx\");\n  for (const [path, comp] of [[\"/backtest\", \"AdminOnlyBacktest\"], [\"/tv-alerts\", \"AdminOnlyTvAlerts\"], [\"/levels\", \"AdminOnlyLevels\"]]) {\n    ok(new RegExp(`path=\"${path}\"\\\\s+element=\\\\{<${comp} />\\\\}`).test(app), `${path} is not behind ${comp}`);\n    const body = app.match(new RegExp(`function ${comp}\\\\(\\\\) \\\\{[\\\\s\\\\S]*?\\\\n\\\\}`));\n    ok(body && /if \\(!isAdminUi/.test(body[0]), `${comp} does not send a standard user back to the Dashboard`);\n  }\n  ok(/if \\(!isAdminUi\\) return <LotsOnlySettings \\/>;/.test(read(\"pages/Settings.jsx\")), \"standard users no longer get the lots-only Settings\");\n});\ntc(\"TC-PHONE-0010\", \"Standard Settings on a phone: label above control, account box inside the card\", () => {\n  const lo = read(\"pages/LotsOnlySettings.jsx\");\n  const f = lo.match(/function Field\\([\\s\\S]*?\\n\\}/);\n  ok(f && /const isMobile = useIsMobile\\(\\);/.test(f[0]) && /flexDirection: isMobile \\? \"column\" : \"row\"/.test(f[0]), \"Field does not stack on a phone\");\n  ok(/const selectStyle = \\{\\n  maxWidth: \"100%\",/.test(read(\"components/AccountSelector.jsx\")), \"account box can grow past its card\");\n});\nconsole.log(`\\n${pass} passed, ${fail} failed`);\nprocess.exit(fail ? 1 : 0);\n",
 "backend/app/license/test_ui_level_rule.py": "\"\"\"UI_ROLES_20261215 — the server's admin/standard rule (TD-233 follow-up).\n\nAdmin users see everything; every other user is standard and gets a limited view. The server decides it from the\nsigned licence alone (license_state.ui_level), so a phone over Tailscale, a browser on the computer and the desktop\nwindow all get the same answer. These checks keep it that way.\n    cd backend && PYTHONPATH=. python3 app/license/test_ui_level_rule.py\n\"\"\"\nimport inspect\nimport pathlib\nimport re\nimport sys\n\nfrom app.license import license_state as L\n\nFAILS = []\n\n\ndef check(tc, cond, msg):\n    print((\"  ✓ \" if cond else \"  ✗ \") + f\"{tc}  {msg}\")\n    if not cond:\n        FAILS.append(tc)\n\n\ndef level(status, ents):\n    L.LICENSE_STATUS, L.ENTITLEMENTS = status, ents\n    return L.ui_level()\n\n\nS = L.LicenseStatus\ncheck(\"TC-PHONE-0007\", all([\n    level(S.VALID, {\"ui_level\": \"admin\"}) == \"admin\",\n    level(S.GRACE, {\"ui_level\": \"admin\"}) == \"admin\",\n    level(S.VALID, {\"ui_level\": \"standard\"}) == \"standard\",\n    level(S.VALID, {}) == \"standard\",\n    level(S.EXPIRED, {\"ui_level\": \"admin\"}) == \"standard\",\n    level(S.UNACTIVATED, {}) == \"standard\",\n    level(S.INVALID, {\"ui_level\": \"admin\"}) == \"standard\",\n]), \"admin only for a usable licence that says admin; anything else is standard\")\n\nAPP = pathlib.Path(__file__).resolve().parents[1]\nsrc = [p for p in APP.rglob(\"*.py\") if not p.name.startswith(\"test_\") and \".bak\" not in p.name]\nwriters = [str(p.relative_to(APP)) for p in src\n           if re.search(r\"license_state\\.(ENTITLEMENTS|ui_level)\\s*=(?!=)\", p.read_text(encoding=\"utf-8\", errors=\"ignore\"))]\ncheck(\"TC-PHONE-0008\", inspect.signature(L.ui_level).parameters == {} and writers == [\"license/license_client.py\"],\n      f\"ui_level() takes nothing from a request, and only the licence client sets it ({writers})\")\n\nFG = (APP / \"utils\" / \"funnel_guard.py\").read_text(encoding=\"utf-8\")\ncheck(\"TC-PHONE-0009\", \"license_state\" not in FG and \"ui_level\" not in FG,\n      \"the Tailscale/Funnel guard only blocks requests; it never changes who sees what\")\n\nprint(f\"\\n{'FAIL' if FAILS else 'OK'}: {3 - len(FAILS)}/3 checks\")\nsys.exit(1 if FAILS else 0)\n"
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
