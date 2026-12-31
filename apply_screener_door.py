#!/usr/bin/env python3
# apply_screener_door.py — fence SCREENER_DOOR_20261231 (DEF-420, TD-435)
# 31 Dec 2026: the Fleet Monitor refused the 10-year highs of the admin's Mac (401, twice), because that Mac was taken out of the fleet. An
# admin's licence, not revoked, on the machine it is bound to, is enough now. Only the Fleet Monitor's server; it needs its own deploy.
# Run: python3 apply_screener_door.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'SCREENER_DOOR_20261231'
PARENTS = {'monitor_server/server.py': 'STOCK_SCREENER_20261231', 'monitor_server/test_screener.py': 'STOCK_SCREENER_20261231'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_screener_door.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['monitor_server/test_screener.py']
EDITS = {
    'monitor_server/server.py': [
        ('    dev = next((d for d in store.devices() if d["key"] == key), None) if lic else None\n    if not dev or lic["revoked"] or str(lic["tier"] or "").upper() != "ADMIN":\n        return JSONResponse({"ok": False, "error": "an admin machine of the fleet is required"}, status_code=401)\n',
         '    # ── SCREENER_DOOR_20261231 ── (DEF-420) an admin\'s licence on its own machine is enough: the admin\'s Mac was taken out of the fleet\n    if not lic or lic["revoked"] or str(lic["tier"] or "").upper() != "ADMIN":\n        return JSONResponse({"ok": False, "error": "an admin licence on its own machine is required"}, status_code=401)\n'),
    ],
    'monitor_server/test_screener.py': [
        ('# monitor_server/test_screener.py — ── STOCK_SCREENER_20261231 ── (TD-434) TC-SCREEN-0001…0028, 0035, 0036\n',
         '# monitor_server/test_screener.py — ── STOCK_SCREENER_20261231 ── (TD-434) TC-SCREEN-0001…0028, 0035, 0036, 0042\n'),
        ('check("TC-SCREEN-0028 only an admin machine of the fleet may bring highs; others and junk are refused", ok.json().get("saved") == 1 and isinstance(ok.json()["need"], list)\n',
         'check("TC-SCREEN-0028 only an admin\'s licence on its own machine may bring highs; others and junk are refused", ok.json().get("saved") == 1 and isinstance(ok.json()["need"], list)\n'),
        ('      and no == [401, 401, 401, 400], (ok.text[:200], no))\n',
         '      and no == [401, 401, 401, 400], (ok.text[:200], no))\nwith store.conn() as c:\n    c.execute("UPDATE devices SET membership=\'out\' WHERE key=\'KEY-ANBU\'")\nout = api.post(H, json={"key": "KEY-ANBU", "machine_id": "HW-ANBU"})\ncheck("TC-SCREEN-0042 the admin\'s Mac may bring highs also after it was taken out of the fleet",\n      not any(d["key"] == "KEY-ANBU" for d in store.devices()) and out.status_code == 200 and isinstance(out.json().get("need"), list), out.text[:200])\n'),
    ],
}
NEW = {
}
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def repo_map():
    for gen, a_ in (("scripts/gen_repo_map.py", []), ("scripts/regression/master_suite.py", ["refresh"])):
        g = os.path.join(repo, gen)
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {gen} {' '.join(a_)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", os.path.relpath(bak, repo))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel, body in NEW.items():
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", os.path.relpath(p, repo)); continue
            os.remove(p); n += 1
            d = os.path.dirname(p)
            if os.path.isdir(os.path.join(d, "__pycache__")) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = rd(p)
        if applied(cur, rel): print("  already applied:", os.path.relpath(p, repo)); continue
        if FENCE in cur: die(f"{os.path.relpath(p, repo)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done, made = [], []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for d in reversed(made):
        shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
        if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map()
try:
    for p, cur, new in plan:
        d = os.path.dirname(p)
        if not os.path.isdir(d): os.makedirs(d); made.append(d)
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="apply_home_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied: an admin machine outside the fleet may bring the 10-year highs. Commit the changed files and this script; the Fleet Monitor needs its own deploy.")
