#!/usr/bin/env python3
"""RAIL_LIVE_DOT_20261216 — DEF-188: in Support → Settings, LIVE strategies sat far right in the rail.

A LIVE row's mode dot has the class 'live', which also matched the top bar's .live{margin-left:auto} (the
'Live · updated' badge): the dot and the name were pushed to the right while PAPER / OFF rows sat at the left.
monitor_server/pages.py: .sr .dot{margin:0;…}. Redeploy the Fleet Monitor (no app release). Test TC-MONSRV-0147.
Run: python3 apply_rail_live_dot.py   ·   --rollback undoes."""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'RAIL_LIVE_DOT_20261216'
PARENT = 'SETTINGS_FRESH_20261216'
PARENT_FILE = 'monitor_server/server.py'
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

SPANS = {}

EDITS = {
 "monitor_server/pages.py": [
  [
   ".sfield label.chk{flex-direction:row;align-items:center;gap:6px}.mhead .switch{margin:0;display:flex;gap:8px;align-items:flex-end}\n.mir .box.mt{margin-top:14px}.mhead2{display:flex;justify-content:space-between;align-items:center;padding:10px 14px;border-bottom:1px solid var(--line)}.mhead2 h4{margin:0}.mcols{display:grid;grid-template-columns:1fr 1fr;gap:12px 22px;align-items:start}@media(max-width:1000px){.mcols{grid-template-columns:1fr}}.mgroup{border:1px solid var(--line);border-radius:8px;padding:10px 12px;background:var(--panel)}.mtitle{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);margin-bottom:8px}.mfield{display:grid;grid-template-columns:minmax(150px,45%) 1fr;gap:10px;align-items:start;padding:7px 0;border-top:1px solid var(--line)}.mfield:first-of-type{border-top:0}.mfield.ind{padding-left:16px}.mfield .ml b{font-size:12px}.mfield .mh{font-size:11px;color:var(--dim);margin-top:3px;line-height:1.35}.mfield .mc{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.mfield .mc input[type=text],.mfield .mc input[type=number],.mfield .mc input[type=time],.mfield .mc select{min-width:90px;max-width:170px}.mfield .mc input.wide{max-width:none;width:100%;font-family:ui-monospace,monospace;font-size:11px}.mfield .mc label.chk{display:flex;align-items:center;gap:5px;font-size:11px;color:var(--dim)}.mnote{font-size:11px;color:var(--dim);margin:0 0 8px}.mgrid table td{padding:4px 6px}.mgrid input[type=number]{width:70px}.mgrid .mpair{display:flex;gap:4px;align-items:center}.mgrid td.sell{color:var(--bad)}.mgrid td.buy{color:var(--up)}/* SUPPORT_MIRROR_20261215: the app's Settings page, mirrored */.slay{display:grid;grid-template-columns:236px minmax(0,1fr);gap:14px;align-items:start;margin-top:14px}@media(max-width:900px){.slay{grid-template-columns:1fr}}.srail{display:flex;flex-direction:column;gap:4px}@media(min-width:901px){.srail{position:sticky;top:62px}}/* SUPPORT_RAIL_FIX_20261215: the rail sticks only beside the settings, never over them */.seg{display:inline-flex;gap:3px;background:rgba(0,0,0,.28);padding:3px;border-radius:6px;border:1px solid var(--line)}.segb{position:relative;padding:4px 14px;border-radius:4px;font-size:11px;font-weight:600;color:var(--dim);cursor:pointer;text-transform:uppercase;letter-spacing:.3px;--sel:#7c6cf0;user-select:none}.segb input{position:absolute;opacity:0;width:0;height:0;margin:0}.segb:has(input:checked){background:var(--sel);color:#fff}.segb.OFF{--sel:#8f7fc2}.segb.OFF:has(input:checked){color:#15102a}.segb.LIVE{--sel:#1f9d55}.segb.PAPER_LIVE{--sel:#b8860b}.segb:has(input:disabled){opacity:.45;cursor:not-allowed}.mir input:disabled,.mir select:disabled{opacity:.5;cursor:not-allowed}.mfield[hidden],.mgroup[hidden]{display:none}.dz{display:inline-flex;gap:4px;align-items:center}/* SUPPORT_ONE2ONE_20261215: the app's toggles, disabled and hidden fields */.sr{display:flex;align-items:center;gap:8px;padding:8px 10px 8px 12px;border-radius:8px;border:1px solid transparent;position:relative;overflow:hidden;text-decoration:none;color:var(--dim)}.sr:hover{text-decoration:none;background:rgba(255,255,255,.04)}.sr.on{background:color-mix(in srgb,var(--ac) 12%,transparent);border-color:color-mix(in srgb,var(--ac) 40%,transparent);color:#fff}.sr .bar{position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--ac);opacity:.55;border-radius:2px 0 0 2px}.sr.on .bar{opacity:1}.sr .dot{width:8px;height:8px;border-radius:50%;flex-shrink:0;background:var(--dim);box-shadow:0 0 6px rgba(164,147,214,.4)}.sr .dot.live{background:var(--up);box-shadow:0 0 6px rgba(57,255,140,.5)}.sr .dot.paper{background:#7c6cf0;box-shadow:0 0 6px rgba(124,108,240,.5)}.sr .txt{min-width:0;display:flex;flex-direction:column}.sr .nm{font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.sr .sub{font-size:9px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim);margin-top:2px}.others{border:1px dashed var(--line);border-radius:8px;padding:4px}.others summary{cursor:pointer;padding:6px 10px;display:flex;flex-direction:column;list-style:none}.others summary .nm{font-size:13px;font-weight:600;color:var(--dim)}.others summary .sub{font-size:9px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim)}.sdetail .mir .box{margin-top:0}.mhead2 .mhl{display:flex;align-items:center;gap:10px;min-width:0}.mhead2 .mhr{display:flex;align-items:center;gap:8px}.idchip{font-size:10px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);border:1px solid var(--line);border-radius:4px;padding:3px 8px;background:var(--bg)}.mhead2 .nm{font-size:16px}.modechip{font-size:10px;letter-spacing:.08em;font-weight:700;border-radius:4px;padding:3px 8px;border:1px solid var(--line);color:var(--dim)}.modechip.live{color:var(--up);border-color:var(--up)}.modechip.paper{color:#b7adff;border-color:#7c6cf0}.sdetail{min-width:0}.sdetail .mcols{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}.sdetail .mgroup{min-width:0}@media(max-width:1200px){.sdetail .mcols{grid-template-columns:minmax(0,1fr)}}/* SUPPORT_RAIL_20261215: the app's Settings rail, one strategy at a time */.mhead .switch label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--dim)}\n\"\"\"\n",
   ".sfield label.chk{flex-direction:row;align-items:center;gap:6px}.mhead .switch{margin:0;display:flex;gap:8px;align-items:flex-end}\n.mir .box.mt{margin-top:14px}.mhead2{display:flex;justify-content:space-between;align-items:center;padding:10px 14px;border-bottom:1px solid var(--line)}.mhead2 h4{margin:0}.mcols{display:grid;grid-template-columns:1fr 1fr;gap:12px 22px;align-items:start}@media(max-width:1000px){.mcols{grid-template-columns:1fr}}.mgroup{border:1px solid var(--line);border-radius:8px;padding:10px 12px;background:var(--panel)}.mtitle{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);margin-bottom:8px}.mfield{display:grid;grid-template-columns:minmax(150px,45%) 1fr;gap:10px;align-items:start;padding:7px 0;border-top:1px solid var(--line)}.mfield:first-of-type{border-top:0}.mfield.ind{padding-left:16px}.mfield .ml b{font-size:12px}.mfield .mh{font-size:11px;color:var(--dim);margin-top:3px;line-height:1.35}.mfield .mc{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.mfield .mc input[type=text],.mfield .mc input[type=number],.mfield .mc input[type=time],.mfield .mc select{min-width:90px;max-width:170px}.mfield .mc input.wide{max-width:none;width:100%;font-family:ui-monospace,monospace;font-size:11px}.mfield .mc label.chk{display:flex;align-items:center;gap:5px;font-size:11px;color:var(--dim)}.mnote{font-size:11px;color:var(--dim);margin:0 0 8px}.mgrid table td{padding:4px 6px}.mgrid input[type=number]{width:70px}.mgrid .mpair{display:flex;gap:4px;align-items:center}.mgrid td.sell{color:var(--bad)}.mgrid td.buy{color:var(--up)}/* SUPPORT_MIRROR_20261215: the app's Settings page, mirrored */.slay{display:grid;grid-template-columns:236px minmax(0,1fr);gap:14px;align-items:start;margin-top:14px}@media(max-width:900px){.slay{grid-template-columns:1fr}}.srail{display:flex;flex-direction:column;gap:4px}@media(min-width:901px){.srail{position:sticky;top:62px}}/* SUPPORT_RAIL_FIX_20261215: the rail sticks only beside the settings, never over them */.seg{display:inline-flex;gap:3px;background:rgba(0,0,0,.28);padding:3px;border-radius:6px;border:1px solid var(--line)}.segb{position:relative;padding:4px 14px;border-radius:4px;font-size:11px;font-weight:600;color:var(--dim);cursor:pointer;text-transform:uppercase;letter-spacing:.3px;--sel:#7c6cf0;user-select:none}.segb input{position:absolute;opacity:0;width:0;height:0;margin:0}.segb:has(input:checked){background:var(--sel);color:#fff}.segb.OFF{--sel:#8f7fc2}.segb.OFF:has(input:checked){color:#15102a}.segb.LIVE{--sel:#1f9d55}.segb.PAPER_LIVE{--sel:#b8860b}.segb:has(input:disabled){opacity:.45;cursor:not-allowed}.mir input:disabled,.mir select:disabled{opacity:.5;cursor:not-allowed}.mfield[hidden],.mgroup[hidden]{display:none}.dz{display:inline-flex;gap:4px;align-items:center}/* SUPPORT_ONE2ONE_20261215: the app's toggles, disabled and hidden fields */.sr{display:flex;align-items:center;gap:8px;padding:8px 10px 8px 12px;border-radius:8px;border:1px solid transparent;position:relative;overflow:hidden;text-decoration:none;color:var(--dim)}.sr:hover{text-decoration:none;background:rgba(255,255,255,.04)}.sr.on{background:color-mix(in srgb,var(--ac) 12%,transparent);border-color:color-mix(in srgb,var(--ac) 40%,transparent);color:#fff}.sr .bar{position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--ac);opacity:.55;border-radius:2px 0 0 2px}.sr.on .bar{opacity:1}.sr .dot{margin:0;width:8px;height:8px;border-radius:50%;flex-shrink:0;background:var(--dim);box-shadow:0 0 6px rgba(164,147,214,.4)}.sr .dot.live{background:var(--up);box-shadow:0 0 6px rgba(57,255,140,.5)}.sr .dot.paper{background:#7c6cf0;box-shadow:0 0 6px rgba(124,108,240,.5)}.sr .txt{min-width:0;display:flex;flex-direction:column}.sr .nm{font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.sr .sub{font-size:9px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim);margin-top:2px}.others{border:1px dashed var(--line);border-radius:8px;padding:4px}.others summary{cursor:pointer;padding:6px 10px;display:flex;flex-direction:column;list-style:none}.others summary .nm{font-size:13px;font-weight:600;color:var(--dim)}.others summary .sub{font-size:9px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim)}.sdetail .mir .box{margin-top:0}.mhead2 .mhl{display:flex;align-items:center;gap:10px;min-width:0}.mhead2 .mhr{display:flex;align-items:center;gap:8px}.idchip{font-size:10px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);border:1px solid var(--line);border-radius:4px;padding:3px 8px;background:var(--bg)}.mhead2 .nm{font-size:16px}.modechip{font-size:10px;letter-spacing:.08em;font-weight:700;border-radius:4px;padding:3px 8px;border:1px solid var(--line);color:var(--dim)}.modechip.live{color:var(--up);border-color:var(--up)}.modechip.paper{color:#b7adff;border-color:#7c6cf0}.sdetail{min-width:0}.sdetail .mcols{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}.sdetail .mgroup{min-width:0}@media(max-width:1200px){.sdetail .mcols{grid-template-columns:minmax(0,1fr)}}/* SUPPORT_RAIL_20261215: the app's Settings rail, one strategy at a time *//* RAIL_LIVE_DOT_20261216 (DEF-188): a LIVE row's dot.live must not take the top bar's .live{margin-left:auto} */.mhead .switch label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--dim)}\n\"\"\"\n",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "\nuv.should_exit = True\n",
   "\n# ── RAIL_LIVE_DOT_20261216 (DEF-188) a LIVE row in the Settings rail stays left-aligned ──\nrail147 = pages._rail([\"IC_V4\", \"IC_V2\"], {\"IC_V4\": {\"trade_execution_mode\": \"LIVE\"}, \"IC_V2\": {\"trade_execution_mode\": \"PAPER\"}},\n                      \"IC_V4\", \"trade_execution_mode\", \"?tab=settings\")\ncheck(\"TC-MONSRV-0147 the Settings rail's mode dot has its own margin (.sr .dot{margin:0…}), so a LIVE row's dot.live \"\n      \"does not take the top bar's .live{margin-left:auto} and push the dot and name to the right (DEF-188)\",\n      '<span class=\"dot live\">' in rail147 and \".sr .dot{margin:0;\" in pages.CSS and \".live{margin-left:auto\" in pages.CSS,\n      rail147[:300])\n\nuv.should_exit = True\n",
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
