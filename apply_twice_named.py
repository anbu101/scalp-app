#!/usr/bin/env python3
# apply_twice_named.py — fence TWICE_NAMED_20270102
# (TD-459, DEF-498) A function, method or class that is defined twice in one file is named at the commit.
# On 2 Jan 2027 two open changes both added a method _tell to the condors' manager. Both scripts went in, Python kept the later one without a word, and the
# calls of the other change would have raised an error on the way of real orders.
# - scripts/checklist/items.py: new item CL-33. It reads every changed .py file and names a double, with both lines. Fine are: a definition with a decorator
#   (property, overload, route), the branches of an if or a try, and a replacement that is meant (_old = name before it). As all items it follows
#   scripts/checklist/MODE: in "observe" it says so and stamps the commit, and stops nothing. TC-GATE-0118 looks at all files of the repo.
# - DEF-498: monitor_server/pages.py had two _px. The ticker's own is _index_px now, so an index at 1 lakh or more is shown as in the app (1,00,000.00).
#   No other figure of the website changes. The website needs its own deploy for it.
# - backend/app/monitor/test_monitor_ship.py: the second test class _Mgr is called _Tsg2Mgr.
# Goes in with and without TD-453 (OWN_STOP_20270102). TD-453 first: its own script does not go in on top of this one.
# The new item works from the commit after this one (the checklist is read from HEAD).
# Run: python3 apply_twice_named.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import base64, hashlib, os, shutil, signal, subprocess, sys, tempfile, zlib
FENCE = 'TWICE_NAMED_20270102'
PARENTS = {'monitor_server/pages.py': 'SENSEX_TICKER_20261230', 'monitor_server/test_monitor_server.py': 'SENSEX_TICKER_20261230', 'backend/app/monitor/test_monitor_ship.py': 'FLEET_STRAT_DETAIL_20261221', 'scripts/checklist/items.py': 'OFF_REST_20261228', 'scripts/test_reliability_checklist.py': 'OFF_REST_20261228'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_twice_named.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['scripts/test_reliability_checklist.py', 'monitor_server/test_monitor_server.py', 'backend/app/monitor/test_monitor_ship.py']
GENERATORS = [['scripts/gen_repo_map.py'], ['scripts/regression/master_suite.py', 'refresh']]
GONE = {}
NEW = {}

EDITS = {
    'monitor_server/pages.py': [
        ('def _px(v: Any) -> str:\n',
         "def _index_px(v: Any) -> str:   # ── TWICE_NAMED_20270102 ── (DEF-498) was _px too: the prices' _px further down had replaced it\n"),
        ('<span class="n">{_px(ltp)}</span><span class="n {"pos"',
         '<span class="n">{_index_px(ltp)}</span><span class="n {"pos"'),
    ],
    'monitor_server/test_monitor_server.py': [
        ('and \'data-index="SENSEX"\' not in _t0, _s3[:900])\n',
         'and \'data-index="SENSEX"\' not in _t0, _s3[:900])\n'
         "# ── TWICE_NAMED_20270102 ── (TD-459, DEF-498) the ticker's own number format, which a later helper of the same name had replaced\n"
         '_s4 = _top(hp(ix={"NIFTY": {"path": [], "ltp": 99999.994, "prev_close": 99000.0}, "BANKNIFTY": {"path": [], "ltp": 100000.0, "prev_close": 100500.0},\n'
         '                  "SENSEX": {"path": [], "ltp": 1234567.8, "prev_close": 1230000.0}}))\n'
         'check("TC-MONSRV-0206 an index at 1 lakh or more is shown in the ticker with Indian grouping, as the app shows it (1,00,000.00, not 100,000.00); "\n'
         '      "just below 1 lakh it is as before",\n'
         '      [_txt(_tk(_s4, n)) for n in ("NIFTY", "BANKNIFTY", "SENSEX")] == ["NIFTY99,999.99+1.01%", "BANKNIFTY1,00,000.00−0.50%", "SENSEX12,34,567.80+0.37%"],\n'
         '      [_txt(_tk(_s4, n)) for n in ("NIFTY", "BANKNIFTY", "SENSEX")])\n'),
    ],
    'backend/app/monitor/test_monitor_ship.py': [
        ('class _Mgr:\n'
         '    def __init__(self, core):',
         "class _Tsg2Mgr:   # ── TWICE_NAMED_20270102 ── was _Mgr, the name of the broker watch's stand-in above\n"
         '    def __init__(self, core):'),
        ('TR.get_tsg2_manager = lambda: _Mgr(_core2)\n',
         'TR.get_tsg2_manager = lambda: _Tsg2Mgr(_core2)\n'),
        ('_held = _Mgr(_core2)\n',
         '_held = _Tsg2Mgr(_core2)\n'),
    ],
    'scripts/checklist/items.py': [
        ('#\n'
         '# The reliability checklist. Each item has\n',
         '#                              ── TWICE_NAMED_20270102 ── CL-33 (TD-459, DEF-498)\n'
         '#\n'
         '# The reliability checklist. Each item has\n'),
        ('    return trig, out, ""\n',
         '    return trig, out, ""\n'
         '\n'
         '\n'
         '# ── CL-33 a name is defined once in its scope (TD-459, DEF-498) ──\n'
         '# ── TWICE_NAMED_20270102 ── two changes made at the same time can both add a function of the same name; both go in, Python keeps the later\n'
         '# one and says nothing. Read per list of statements, so the two branches of an `if` or a `try` are no double. On 2 Jan 2027 it found two\n'
         '# in the whole repo (DEF-498 and a test class); the three replacements that are meant keep the first one under another name first.\n'
         'DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)\n'
         '\n'
         '\n'
         'def _let_go(st, name):\n'
         '    """`_old = name` (also in a tuple) or `del name`: the next definition of this name is meant."""\n'
         '    def is_it(x):\n'
         '        return isinstance(x, ast.Name) and x.id == name\n'
         '    if isinstance(st, ast.Delete):\n'
         '        return any(is_it(t) for t in st.targets)\n'
         '    if not isinstance(st, ast.Assign):\n'
         '        return False\n'
         '    for t in st.targets:\n'
         '        both = isinstance(t, ast.Tuple) and isinstance(st.value, ast.Tuple) and len(t.elts) == len(st.value.elts)\n'
         '        if any(is_it(v) and not is_it(k) for k, v in (zip(t.elts, st.value.elts) if both else [(t, st.value)])):\n'
         '            return True\n'
         '    return False\n'
         '\n'
         '\n'
         'def named_twice(src):\n'
         '    """[(line, name with its class or function, line of the definition it replaces)]. A definition with a decorator is no double\n'
         '    (property and setter, overload, route)."""\n'
         '    out, todo = [], [(ast.parse(src), "")]\n'
         '    while todo:\n'
         '        node, scope = todo.pop()\n'
         '        if isinstance(node, DEFS):\n'
         '            scope += node.name + "."\n'
         '        for part in ("body", "orelse", "finalbody"):\n'
         '            rows, last = getattr(node, part, None), {}\n'
         '            for i, st in enumerate(rows if isinstance(rows, list) else []):\n'
         '                if not isinstance(st, DEFS):\n'
         '                    continue\n'
         '                j, last[st.name] = last.get(st.name), i\n'
         '                if (j is not None and not st.decorator_list and not rows[j].decorator_list\n'
         '                        and not any(_let_go(x, st.name) for x in rows[j + 1:i])):\n'
         '                    out.append((st.lineno, scope + st.name, rows[j].lineno))\n'
         '        todo += [(ch, scope) for ch in ast.iter_child_nodes(node)]\n'
         '    return sorted(out)\n'
         '\n'
         '\n'
         'def cl33(ctx):\n'
         '    fs = [f for f in ctx.files if f.status != "D" and f.path.endswith(".py")]\n'
         '    out = []\n'
         '    for f in fs:\n'
         '        try:\n'
         '            twice = named_twice(f.new_text())\n'
         '        except (SyntaxError, ValueError):            # (no Python that can be read)\n'
         '            continue\n'
         '        out += [f"{f.path}:{n}: {name} is defined a second time and replaces the one at line {first}; Python says nothing, and calls "\n'
         '                f"meant for the first get this one (DEF-498). Give one of them its own name. If the replacement is meant, keep the "\n'
         '                f"first under another name before it: _old = {name.rsplit(\'.\', 1)[-1]}" for n, name, first in twice]\n'
         '    return bool(fs), out, f"{len(fs)} file(s) scanned" if fs else ""\n'),
        (')"),\n'
         ']\n',
         ')"),\n'
         '    dict(id="CL-33", kind="auto", title="A name is defined once in its scope", fn=cl33,\n'
         '         trigger="a .py file is added or changed",\n'
         '         check="no function, method or class is defined twice in the same list of statements of the file. Fine: one of the two "\n'
         '               "has a decorator, they stand in two branches of an if / try, or the first is kept under another name before "\n'
         '               "the second (_old = name)",\n'
         '         incidents="TD-459 (2 Jan 2027: two open changes both added _tell to ICGroupManager, with other arguments; both apply "\n'
         '                   "scripts went in, and the calls of the one would have raised a TypeError on the way of real orders), DEF-498 "\n'
         '                   "(the website ticker\'s _px replaced by a later _px, unseen for twelve days)"),\n'
         ']\n'),
    ],
    'scripts/test_reliability_checklist.py': [
        ('#\n'
         '# Checks of the diff-triggered checklist (',
         '#                                     ── TWICE_NAMED_20270102 ── (TD-459) TC-GATE-0115…0118 (CL-33); 0038/0040 take any number of items\n'
         '#\n'
         '# Checks of the diff-triggered checklist ('),
        ('chk("TC-GATE-0038", "--list shows 31 items, each with trigger, check and incidents",\n'
         '    "31 items" in out and out.count("incidents:") == 31 and out.count("trigger:") == 31, out[:300])',
         'N_ITEMS = open(ITEMS, encoding="utf-8").read().count("    dict(id=\\"CL-")   # ── TWICE_NAMED_20270102 ── WAS: a number that every new item had to change\n'
         'chk("TC-GATE-0038", "--list shows every item, each with trigger, check and incidents",\n'
         '    N_ITEMS >= 32 and f"{N_ITEMS} items" in out and out.count("incidents:") == N_ITEMS and out.count("trigger:") == N_ITEMS, out[:300])'),
        ('    (fin, fin2, out[-600:], out2[-600:]))\n'
         'shutil.rmtree(d, ignore_errors=True)\n',
         '    (fin, fin2, out[-600:], out2[-600:]))\n'
         'shutil.rmtree(d, ignore_errors=True)\n'
         '\n'
         '# ── TWICE_NAMED_20270102 ── CL-33: a name is defined once in its scope (TD-459, DEF-498) ──\n'
         'd = repo()\n'
         'TELL = ("class ICGroupManager:\\n    def _tell(self, leg, alert):\\n        self.say.append(alert)\\n\\n    def flat(self, leg):\\n        self._tell(leg, {})\\n\\n"\n'
         '        "    def _tell(self, text):\\n        notify(text)\\n")\n'
         'PX = "def _px(v):\\n    return inr(v)\\n\\n\\ndef tick(v):\\n    return _px(v)\\n\\n\\ndef _px(v):\\n    return f\'{v:,.2f}\'\\n"\n'
         'DEEP = ("def outer():\\n    async def a():\\n        pass\\n\\n    def a():\\n        pass\\n    return a\\n\\n\\nclass K:\\n    pass\\n\\n\\nuse = K()\\n\\n\\nclass K:\\n    pass\\n\\n\\n"\n'
         '        "if use:\\n    def b():\\n        pass\\n\\n    def b():\\n        pass\\n\\n\\nK = wrap(K)\\n\\n\\nclass K:\\n    pass\\n")\n'
         'got = [one(d, p, t) for p, t in (("backend/app/engine/ic/ic_group_manager.py", TELL), ("monitor_server/pages.py", PX), ("scripts/deep.py", DEEP))]\n'
         'outs = [o for _, o, _ in got]\n'
         'chk("TC-GATE-0115", "CL-33: a method, function or class defined twice in the same scope fails, naming it, both lines and DEF-498; also in a function, "\n'
         '    "in one branch of an if, when the first one was used in between, and a third time",\n'
         '    [status_of(f, "CL-33") for _, _, f in got] == ["fail"] * 3\n'
         '    and "ic_group_manager.py:8: ICGroupManager._tell is defined a second time and replaces the one at line 2;" in outs[0] and "DEF-498" in outs[0]\n'
         '    and "pages.py:9: _px is" in outs[1] and "at line 1;" in outs[1]\n'
         '    and all(x in outs[2] for x in ("deep.py:5: outer.a is", "deep.py:17: K is", "at line 10;", "deep.py:25: b is", "deep.py:32: K is", "at line 17;")),\n'
         '    [(f, o[-900:]) for _, o, f in got])\n'
         'MEANT = ("from typing import overload\\n\\n\\ndef f(d):\\n    return d\\n\\n\\n_f_raw = f\\n\\n\\ndef f(d):\\n    return _f_raw(d)\\n\\n\\ndef g():\\n    pass\\n\\n\\ndef h():\\n    pass\\n\\n\\n"\n'
         '         "_g_old, _h_old = g, h\\n\\n\\ndef g():\\n    pass\\n\\n\\ndef h():\\n    pass\\n\\n\\ndef t():\\n    pass\\n\\n\\ndel t\\n\\n\\ndef t():\\n    pass\\n")\n'
         'DECO = ("class A:\\n    @property\\n    def x(self):\\n        return 1\\n\\n    @x.setter\\n    def x(self, v):\\n        pass\\n\\n    @overload\\n    def y(self, a): ...\\n\\n"\n'
         '        "    def y(self, a):\\n        return a\\n\\n    def z(self):\\n        pass\\n\\n    @cached(z)\\n    def z(self):\\n        pass\\n\\n    def same(self):\\n        pass\\n\\n\\nclass B:\\n    def same(self):\\n        pass\\n\\n\\n"\n'
         '        "@router.post(\'/a\')\\ndef save():\\n    pass\\n\\n\\n@router.post(\'/b\')\\ndef save():\\n    pass\\n")\n'
         'BRANCH = ("try:\\n    import x\\n\\n    def p():\\n        return x\\nexcept ImportError:\\n    def p():\\n        return None\\n\\n"\n'
         '          "if x:\\n    def q():\\n        return 1\\nelif p:\\n    def q():\\n        return 2\\nelse:\\n    def q():\\n        return 3\\n")\n'
         'got = [one(d, p, t) for p, t in (("scripts/meant.py", MEANT), ("scripts/deco.py", DECO), ("scripts/branch.py", BRANCH), ("scripts/broken.py", "def f(:\\n"),\n'
         '                                 ("docs/names.md", PX))]\n'
         'chk("TC-GATE-0116", "CL-33: a replacement that is meant passes (the first is kept under another name, or deleted), and so do definitions with a decorator, "\n'
         '    "two branches of an if or a try, the same method in two classes, and a file that is no readable Python; a file of another kind is not looked at",\n'
         '    [status_of(f, "CL-33") for _, _, f in got] == ["pass"] * 4 + [None], [(f, o[-500:]) for _, o, f in got])\n'
         'git(d, "rm", "-q", "scripts/meant.py")\n'
         'rc, out, fin = commit(d)\n'
         'chk("TC-GATE-0117", "CL-33: a commit that only takes a file out does not trigger it", status_of(fin, "CL-33") is None, fin)\n'
         'shutil.rmtree(d, ignore_errors=True)\n'),
        ('chk("TC-GATE-0040", "items: unique ids CL-01…CL-31, kind auto|ack, every item names its incidents",\n'
         '    ids == [f"CL-{n:02d}" for n in range(1, 32)] and all(',
         'chk("TC-GATE-0040", "items: every id once and in order (a number may be missing: another open change has it), kind auto|ack, every item names its incidents",\n'
         '    ids == sorted(set(ids)) and all(re.fullmatch(r"CL-\\d\\d", i) for i in ids) and all('),
        ('ids = [i["id"] for i in ns["ITEMS"]]\n',
         'ids = [i["id"] for i in ns["ITEMS"]]\n'
         '# ── TWICE_NAMED_20270102 ── the commit check only looks at the files of the commit, and in observe mode it stops nothing: this looks at all of them\n'
         'twice = []\n'
         'for p in subprocess.run(["git", "ls-files", "-z", "--", "*.py", ":!desktop/src-tauri/backend", ":!apply_*.py"], cwd=ROOT,\n'
         '                        capture_output=True, text=True).stdout.split("\\0"):\n'
         '    try:\n'
         '        twice += [(p, *t) for t in ns["named_twice"](open(os.path.join(ROOT, p), encoding="utf-8").read())] if p else []\n'
         '    except (OSError, SyntaxError, ValueError):\n'
         '        continue\n'
         'chk("TC-GATE-0118", "no function, method or class of this repo is defined twice in the same scope", not twice, twice)\n'),
        ('import os\n'
         'import shutil\n',
         'import os\n'
         'import re\n'
         'import shutil\n'),
    ],
}
# TD-453 (OWN_STOP_20270102) had to change the same two lines of the checklist's tests. Where it is there, they read:
WITH_OWN_STOP = [
        ('chk("TC-GATE-0038", "--list shows 31 items, each with trigger, check and incidents",\n'
         '    "31 items" in out and out.count("incidents:") == 31 and out.count("trigger:") == 31, out[:300])',
         'chk("TC-GATE-0038", "--list shows 32 items, each with trigger, check and incidents",\n'
         '    "32 items" in out and out.count("incidents:") == 32 and out.count("trigger:") == 32, out[:300])'),
        ('chk("TC-GATE-0040", "items: unique ids CL-01…CL-31, kind auto|ack, every item names its incidents",\n'
         '    ids == [f"CL-{n:02d}" for n in range(1, 32)] and all(',
         'chk("TC-GATE-0040", "items: unique ids CL-01…CL-32, kind auto|ack, every item names its incidents",\n'
         '    ids == [f"CL-{n:02d}" for n in range(1, 33)] and all('),
]
_t = os.path.join(repo, 'scripts/test_reliability_checklist.py')
if os.path.exists(_t) and 'OWN_STOP_20270102' in open(_t, encoding='utf-8').read():
    EDITS['scripts/test_reliability_checklist.py'] = [(dict(WITH_OWN_STOP).get(o, o), n) for o, n in EDITS['scripts/test_reliability_checklist.py']]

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
        from concurrent.futures import ThreadPoolExecutor
        one = lambda t: subprocess.run([sys.executable, rs, t], cwd=repo, env=env, capture_output=True, text=True)
        with ThreadPoolExecutor(4) as ex: res = list(ex.map(one, TESTS))      # side by side, four at a time
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    bad = [(t, r) for t, r in zip(TESTS, res) if r.returncode or "no such file" in (r.stdout + r.stderr).lower()]
    idle = [t for t, r in zip(TESTS, res) if "1 not runnable here" in r.stdout]
    print(f"  {len(TESTS) - len(bad) - len(idle)} of {len(TESTS)} suites pass" + (f"; not runnable with this Python: {', '.join(idle)}" if idle else ""))
    if bad:
        for t, r in bad: print(f"--- {t}\n" + (r.stdout + r.stderr)[-2500:])
        undo(); die("suites failed - restored")
print('ok TWICE_NAMED_20270102 applied: a name that is defined twice in a file is named at the commit. The website shows the new ticker after its next deploy.')
