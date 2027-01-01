#!/usr/bin/env python3
# apply_attrs_pin.py — fence ATTRS_PIN_20270101
# apply_attrs_pin.py - fence ATTRS_PIN_20270101 (DEF-430, TD-439).
# attrs 26.2.0 (out since 31 Dec 2026) made the packed backend stop at its start: PyInstaller does not see attr.validators in it.
# backend/requirements.txt fixes attrs to 26.1.0, the version of the build of 31 Dec 2026; the Mac build stops when attr.validators is not packed.
# Run: python3 apply_attrs_pin.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'ATTRS_PIN_20270101'
PARENTS = {}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_attrs_pin.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['scripts/test_build_pins.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}

EDITS = {
    'backend/requirements.txt': [
        ('\n'
         'matplotlib==3.7.5\n',
         '\n'
         '# ── ATTRS_PIN_20270101 ── (DEF-430) twisted (through kiteconnect) pulls attrs without an upper bound. attrs 26.2.0 (out since\n'
         '# 31 Dec 2026) loads attr.validators only when it is asked for, PyInstaller does not see it, and the packed backend stops at its\n'
         '# start: "No module named \'attr.validators\'". Before raising this, build the app and start its packed backend once.\n'
         'attrs==26.1.0\n'
         '\n'
         'matplotlib==3.7.5\n'),
    ],
    'desktop/build-scalp.sh': [
        ('    "app.utils.fo_exchange",\n',
         '    "app.utils.fo_exchange",\n'
         '    "attr.validators",        # ── ATTRS_PIN_20270101 ── (DEF-430) without it the packed backend does not start\n'),
    ],
}

NEW = {                                                                      # path: (hash, may be run, packed text); the files stand in plain text in the repo
    'scripts/test_build_pins.py': ('9e80f1ebc38816c1', False,
    ('c-nPSZEw>s5dNNDak7vW(<DnXG}uHx6t+o~Hdfm13tfra#A!`4+r-Y=GEL$~@C*4RoRjW_3DPRDeZJ?OyL*lh;{E>h6aUbkOh)5$IQWz%aq>3q#$DK1{FBqO@XbL?VaT!-TW|w*$wA|W=fJdvj7h017|SXPYhjnFwgIe{%<@}afiNKXni~sB'
     'Hm*6_f+~Q)ycT61d81k$gWjT_JOGnbLR+(6)iO1;u-rs?`*@05n>KE#7SfqKf=P%QtuVGS537nltjyMU-stjj0zI@xn%QNPi%PN^?*DJk=Ei;fG%ZBQ)09%`o%ILjW5k%wJkQH{fgxD#YkKSfJ}zren#)IwZ%Rnt#SK8y0JzLlF65#|YFmWw'
     '2nA-KXr0|taa&gsil~95yBOJ$XDi=k0XTjEs8s+9WqX9|;_6CB>-z*?*dLF9fGF@1@X~PHfFlhUs{=N}7r|erfx?eZ{<>Y@_30gg-_Ho9>%h_K`l?n>G@B|!*mN#)<mGs}K44vPky*duQ6Xf`%F?gMSAW_Mzp(H}93G`nIP1_}&%Yjb=(TzM'
     'iUe%|$=vBk=KB@@UW<y~aA{3sH<nO$Bf3B?Z57DmWBB1}aDEcTaok0J!mO=~lUE@&C`GGKU>s0#MxfH>yi{vQ4x_|rkyjjs+kr%pmL-bP(KLW-r$k{9&epo*zANX3LZK?yfRNCrY{9MHMss10jtGs6E(IP&gieo>8HM-YCx-zf$oi!VX0X6f'
     'IKU#cDd*g*tkV09jzg2NQb%U_1UfqXd^H%Io;bB(z%HG3XAibndl1k5Rh7iia}##KvUa#|D3vxYe+iCFbjwPSGppLdx%LYAe4cmhK%hPH!h!6$yG<(8YlT;ky97cgQTL59=sn^X!}9>{o*xzr=O`!C!)c881{3Kzb+t3q$S<beAH~9KRs')),
}

sha = lambda b: hashlib.sha256(b).hexdigest()[:16]
def body_of(rel):
    h, _, t = NEW[rel]; b = zlib.decompress(base64.b85decode(t))
    if sha(b) != h: die(f"the packed text of {rel} is damaged")
    return b
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p):
    with open(p, "rb") as f: return f.read()
def wr(p, b):
    with open(p, "wb") as f: f.write(b)
name = lambda p: os.path.relpath(p, repo)
def generate():
    for cmd in GENERATORS:
        g = os.path.join(repo, cmd[0])
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + cmd[1:], cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {' '.join(cmd)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw.encode() in cur for _, nw in EDITS[rel])
def tidy(d):
    while os.path.isdir(d) and d != repo:
        if [x for x in os.listdir(d) if x != "__pycache__"]: return
        shutil.rmtree(d, ignore_errors=True); d = os.path.dirname(d)
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", name(bak))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw.encode(), old.encode())
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel in NEW:
        body = body_of(rel)
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", name(p)); continue
            os.remove(p); n += 1; tidy(os.path.dirname(p))
    for rel in GONE:
        for p in copies(rel):
            bak = p + ".bak-" + FENCE
            if os.path.exists(bak) and not os.path.exists(p):
                os.makedirs(os.path.dirname(p), exist_ok=True); shutil.copy2(bak, p); os.remove(bak); n += 1
            elif not os.path.exists(p): print("  no backup, take it from git:", name(p))
    generate(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if _pf in GONE and not os.path.exists(os.path.join(repo, _pf)): continue      # this change takes it out: it was applied before
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence.encode() not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan, there = [], 0
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{name(p)} missing")
        cur = rd(p)
        if applied(cur, rel): there += 1; continue
        if FENCE.encode() in cur: die(f"{name(p)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old.encode()) != 1: die(f"{name(p)}: expected 1 match, found {new.count(old.encode())}: {old[:80]!r}")
            new = new.replace(old.encode(), nw.encode())
        plan.append((p, cur, new))
for rel in NEW:
    body = body_of(rel)
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: there += 1; continue
        if os.path.exists(p): die(f"{name(p)} exists with other content")
        plan.append((p, None, body))
for rel, h in GONE.items():
    for p in copies(rel):
        if not os.path.exists(p): there += 1; continue
        if sha(rd(p)) != h: die(f"{name(p)} is to go, but it was changed since: look at it first")
        plan.append((p, rd(p), None))
if not plan: print(f"ok already applied ({there} files)"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [name(p) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done = []
def undo():
    for p, cur in reversed(done):
        bak = p + ".bak-" + FENCE
        if cur is None:
            if os.path.exists(p): os.remove(p)
            tidy(os.path.dirname(p))
        elif os.path.exists(bak): os.makedirs(os.path.dirname(p), exist_ok=True); shutil.copy2(bak, p); os.remove(bak)
        else: wr(p, cur)
    generate()
try:
    for p, cur, new in plan:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if cur is not None: shutil.copy2(p, p + ".bak-" + FENCE)
        done.append((p, cur))
        if new is None: os.remove(p); print("  removed", name(p)); continue
        wr(p, new); rel = name(p)
        if cur is None and NEW.get(rel, NEW.get(rel.replace("desktop/src-tauri/", "", 1), (0, False)))[1]: os.chmod(p, 0o755)
        print("  " + ("wrote" if cur is None else "patched"), rel)
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
for p, _, new in plan:
    if new is None: tidy(os.path.dirname(p)) if not [x for x in os.listdir(os.path.dirname(p)) if x != "__pycache__"] else None
generate()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="apply_home_"); env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:]); undo(); die("suites failed - restored")
print('ok ATTRS_PIN_20270101 applied: the app is built with attrs 26.1.0.')
