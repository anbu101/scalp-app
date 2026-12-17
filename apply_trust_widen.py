#!/usr/bin/env python3
# apply_trust_widen.py — fence TRUST_WIDEN_20261217 (parents: SLIP_SOURCE_20261217, TRUST_VIEW_20261217)
# 17 Dec 2026 (TD-281, phase P5 of the backtest-trust design TD-273): the "when needed" items, made ready.
# Apply after apply_slip_source.py is committed.
#   * A strategy the bridge does not replay yet (Tigris 2, Harbor, …) that trades LIVE is no longer silent:
#     trust_live.uncovered() counts its LIVE legs since the window's start, the evening line names it
#     ("Not measured yet …") and Analytics → Trust shows it. Its fills are already on the Slippage tab (P4).
#   * A Mac that trades LIVE again sends its copy as a rescue kit (scripts/trust_export_machine.command, P0);
#     POST /api/trust/import_kit and "Add a machine's copy" on the Trust tab store it as its own source.
# Not here: the bridge itself for Tigris 2 / Harbor (needs their parity replay and LIVE legs to check against).
# Tests: backend/app/trust/test_trust_widen.py TC-TRUST-0102..0105.
# Run: python3 apply_trust_widen.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "TRUST_WIDEN_20261217"
PARENTS = {"backend/app/slippage/slip_resolve.py": "SLIP_SOURCE_20261217",
           "backend/app/trust/trust_routes.py": "TRUST_VIEW_20261217",
           "frontend/src/components/analytics/TrustPanel.jsx": "TRUST_VIEW_20261217"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_trust_widen.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/trust"]
EDITS = {
 "backend/app/trust/trust_live.py": [
  [
   "def first_path(*cands) -> Path:",
   "def uncovered(app_db, d_from: Optional[str] = None, sids=SIDS) -> Dict[str, int]:\n    \"\"\"── TRUST_WIDEN_20261217 ── LIVE legs, entered on or after d_from, of strategies the bridge does not\n    replay yet ({strategy: legs}). The shared LIVE table only; {} when it cannot be read.\"\"\"\n    out: Dict[str, int] = {}\n    try:\n        c = _ro(app_db)\n        try:\n            if \"trades\" not in _tables(c):\n                return out\n            for r in c.execute(\"SELECT strategy_id, entry_time FROM trades\"):\n                sid = str(r[\"strategy_id\"] or \"\")\n                if not sid or sid in sids:\n                    continue\n                try:\n                    dt = _dt(r[\"entry_time\"])\n                except Exception:\n                    dt = None\n                if dt is None or (d_from and dt.date().isoformat() < d_from):\n                    continue\n                out[sid] = out.get(sid, 0) + 1\n        finally:\n            c.close()\n    except Exception:\n        return {}\n    return out\n\n\ndef first_path(*cands) -> Path:"
  ]
 ],
 "backend/app/trust/trust_job.py": [
  [
   "    s[\"unexplained_max\"] = round(worst, 2)\n",
   "    s[\"unexplained_max\"] = round(worst, 2)\n    # ── TRUST_WIDEN_20261217 ── a strategy outside the bridge that traded LIVE in this window is named\n    s[\"uncovered\"] = TL.uncovered(TL.first_path(tree / \"data\" / \"app.db\", tree / \"db\" / \"app.db\"), d_from)\n"
  ],
  [
   "    if len(lines) == 1:\n        lines.append(\"no LIVE trades to measure yet\")\n    return \"\\n\".join(lines)\n",
   "    if len(lines) == 1:\n        lines.append(\"no LIVE trades to measure yet\")\n    unc = summary.get(\"uncovered\") or {}\n    if unc:                                                # ── TRUST_WIDEN_20261217 ──\n        lines.append(\"Not measured yet (traded LIVE): \"\n                     + \", \".join(f\"{_codename(sid)} {n} leg(s)\" for sid, n in sorted(unc.items())))\n    return \"\\n\".join(lines)\n\n\ndef _codename(sid: str) -> str:\n    try:\n        from app.config.strategy_display import codename\n        return codename(sid) or sid\n    except Exception:\n        return sid\n"
  ],
  [
   "def week_text(run: dict, day_rows: List[dict], today: date) -> str:",
   "def import_async(folder, d_from: str, d_to: str, source: str, label: str) -> bool:\n    \"\"\"── TRUST_WIDEN_20261217 ── import_kit() in the background (Analytics → Trust). False when a run or an\n    import is already going. The kit's own calendar.csv / marks.csv are used when the folder has them.\"\"\"\n    import threading\n    if _RUNNING[\"on\"]:\n        return False\n    _RUNNING[\"on\"] = True\n    folder = Path(folder)\n\n    def work():\n        try:\n            import_kit(folder, d_from, d_to, source=source, label=label,\n                       calendar_csv=folder / \"calendar.csv\", marks_csv=folder / \"marks.csv\")\n        except Exception as e:\n            _audit(f\"kit import failed: {type(e).__name__}\")\n        finally:\n            _RUNNING[\"on\"] = False\n    threading.Thread(target=work, name=\"trust-import\", daemon=True).start()\n    return True\n\n\ndef week_text(run: dict, day_rows: List[dict], today: date) -> str:"
  ]
 ],
 "backend/app/trust/trust_routes.py": [
  [
   "@router.get(\"/marks\")\ndef marks():",
   "@router.post(\"/import_kit\")\ndef import_kit(body: dict):\n    \"\"\"── TRUST_WIDEN_20261217 ── a machine's rescue kit (scripts/trust_export_machine.command, unpacked on this\n    computer) becomes its own source. Body: folder, d_from, d_to, label. Read-only on the kit.\"\"\"\n    _admin()\n    folder = Path(str(body.get(\"folder\") or \"\").strip()).expanduser()\n    d_from, d_to = _day(body.get(\"d_from\")), _day(body.get(\"d_to\"))\n    label = re.sub(r\"\\s+\", \" \", re.sub(r\"[^A-Za-z0-9 ._-]+\", \" \", str(body.get(\"label\") or \"\"))).strip()[:40]\n    if not label or d_from > d_to:\n        raise HTTPException(400, \"a name and a from / to day (from ≤ to) are needed\")\n    if not folder.is_absolute() or not (folder / \"db\" / \"app.db\").is_file():\n        raise HTTPException(400, \"not a rescue kit folder: it has no db/app.db\")\n    source = \"kit-\" + re.sub(r\"[^a-z0-9]+\", \"-\", label.lower()).strip(\"-\")\n    return {\"ok\": True, \"source\": source, \"started\": TJ.import_async(folder, d_from, d_to, source, label)}\n\n\n@router.get(\"/marks\")\ndef marks():"
  ]
 ],
 "frontend/src/components/analytics/TrustPanel.jsx": [
  [
   "  const [form, setForm] = useState({ day: \"\", strategy: \"VET_V1\", clean: \"N\", note: \"\" });\n",
   "  const [form, setForm] = useState({ day: \"\", strategy: \"VET_V1\", clean: \"N\", note: \"\" });\n  const [kit, setKit] = useState({ folder: \"\", d_from: \"\", d_to: \"\", label: \"\" });   // ── TRUST_WIDEN_20261217 ──\n"
  ],
  [
   "  const saveDay = async () => {",
   "  const importKit = async () => {   // ── TRUST_WIDEN_20261217 ──\n    setMsg(\"\");\n    try { const r = await api(\"/api/trust/import_kit\", \"POST\", kit); setMsg(r.started ? \"Reading the copy and replaying its sessions; this takes a few minutes. Reload to see it.\" : \"A run is already going; try again when it ends.\"); }\n    catch (e) { setMsg(e.message); }\n  };\n  const saveDay = async () => {"
  ],
  [
   "            {(sum.kill_days || []).length > 0 &&",
   "            {Object.keys(sum.uncovered || {}).length > 0 && (\n              <div style={{ color: colors.loss }}>Traded LIVE and not measured here yet: {Object.entries(sum.uncovered).map(([sid, n]) => `${sid} ${n} leg(s)`).join(\", \")}. Their fills are on the Slippage tab.</div>\n            )}\n            {(sum.kill_days || []).length > 0 &&"
  ],
  [
   "    </div>\n  );\n}\n",
   "      {/* ── TRUST_WIDEN_20261217 ── another machine that traded LIVE: its rescue kit, unpacked on this computer */}\n      <div style={{ fontSize: 13, fontWeight: 700, color: colors.text.primary, margin: `${spacing.md}px 0 ${spacing.xs}px` }}>Add a machine's copy</div>\n      <div style={{ display: \"flex\", gap: spacing.sm, flexWrap: \"wrap\", alignItems: \"center\" }}>\n        <input aria-label=\"Kit folder\" type=\"text\" placeholder=\"Folder of the unpacked rescue kit\" value={kit.folder} onChange={(e) => setKit({ ...kit, folder: e.target.value })} style={{ ...inp, flex: \"2 1 240px\" }} />\n        <input aria-label=\"From day\" type=\"text\" placeholder=\"From YYYY-MM-DD\" value={kit.d_from} onChange={(e) => setKit({ ...kit, d_from: e.target.value })} style={inp} />\n        <input aria-label=\"To day\" type=\"text\" placeholder=\"To YYYY-MM-DD\" value={kit.d_to} onChange={(e) => setKit({ ...kit, d_to: e.target.value })} style={inp} />\n        <input aria-label=\"Name\" type=\"text\" placeholder=\"Name, e.g. Mac January\" value={kit.label} onChange={(e) => setKit({ ...kit, label: e.target.value })} style={inp} />\n        <button type=\"button\" onClick={importKit} style={btnS}>Import</button>\n      </div>\n    </div>\n  );\n}\n"
  ]
 ]
}
NEW = {
 "backend/app/trust/test_trust_widen.py": "#!/usr/bin/env python3\n# backend/app/trust/test_trust_widen.py — ── TRUST_WIDEN_20261217 ── (TD-281) TC-TRUST-0102…0105\n#\n# A strategy outside the bridge that trades LIVE is named (count, evening line); a rescue kit is imported\n# from the app as its own source, admin only, with its inputs checked. Throw-away folder; no network.\n#\n#   python3 backend/app/trust/test_trust_widen.py\nimport os\nimport shutil\nimport sqlite3\nimport sys\nimport tempfile\nimport time\nfrom datetime import datetime, timedelta, timezone\nfrom pathlib import Path\n\nROOT = Path(tempfile.mkdtemp(prefix=\"trust_widen_test_\"))\nos.environ[\"HOME\"] = str(ROOT / \"home\")\nos.environ[\"USERPROFILE\"] = str(ROOT / \"home\")\n(ROOT / \"home\").mkdir()\nfor _v in (\"SCALP_APP_HOME\", \"DB_PATH\", \"SCALP_DATA_DIR\", \"SCALP_SUPERVISED\"):\n    os.environ.pop(_v, None)\nsys.path.insert(0, str(Path(__file__).resolve().parents[2]))\n\nfrom fastapi import HTTPException  # noqa: E402\nfrom app.trust import trust_job as TJ, trust_live as TL, trust_routes as R  # noqa: E402\n\nIST = timezone(timedelta(hours=5, minutes=30))\nFAILS, PASSES = [], [0]\n\n\ndef check(tc, name, cond, detail=\"\"):\n    if cond:\n        PASSES[0] += 1\n        print(f\"  ok   {tc} {name}\")\n    else:\n        FAILS.append(f\"{tc} {name}\")\n        print(f\"  FAIL {tc} {name}  -> {str(detail)[:400]}\")\n\n\ndef ts(day, hms):\n    return int(datetime.fromisoformat(f\"{day} {hms}\").replace(tzinfo=IST).timestamp())\n\n\ndef code(fn, *a):\n    try:\n        fn(*a)\n        return 200\n    except HTTPException as e:\n        return e.status_code\n\n\nkit = ROOT / \"kit\"\n(kit / \"db\").mkdir(parents=True)\nc = sqlite3.connect(kit / \"db\" / \"app.db\")\nc.execute(\"CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, entry_time INT)\")\nc.executemany(\"INSERT INTO trades VALUES (?,?,?)\", [\n    (\"a\", \"TSG_V2\", ts(\"2026-12-16\", \"10:00:00\")), (\"b\", \"TSG_V2\", ts(\"2026-12-17\", \"10:00:00\")),\n    (\"c\", \"HA_V1\", ts(\"2026-12-17\", \"11:00:00\")), (\"d\", \"TSG_V2\", ts(\"2026-12-10\", \"10:00:00\")),\n    (\"e\", \"IC_V2\", ts(\"2026-12-17\", \"10:00:00\")), (\"f\", None, ts(\"2026-12-17\", \"10:00:00\")), (\"g\", \"HA_V1\", None)])\nc.commit()\nc.close()\n\n# ── TC-TRUST-0102: the count ──\nprint(\"outside the bridge\")\nu = TL.uncovered(kit / \"db\" / \"app.db\", \"2026-12-16\")\ncheck(\"TC-TRUST-0102\", \"LIVE legs since the window's start, per strategy the bridge does not replay\",\n      u == {\"TSG_V2\": 2, \"HA_V1\": 1}, u)\ncheck(\"TC-TRUST-0102\", \"no start day counts them all\", TL.uncovered(kit / \"db\" / \"app.db\")[\"TSG_V2\"] == 3)\ncheck(\"TC-TRUST-0102\", \"a database that cannot be read gives nothing, never an exception\",\n      TL.uncovered(ROOT / \"nope.db\") == {} and TL.uncovered(kit / \"db\") == {})\n\n# ── TC-TRUST-0103: the evening line and the stored summary ──\nprint(\"evening line\")\nbase = {\"window\": {\"from\": \"2026-12-16\", \"to\": \"2026-12-17\"}, \"S\": {}, \"G\": {}}\nline = TJ.line_for(dict(base, uncovered={\"TSG_V2\": 2, \"HA_V1\": 1}))\ncheck(\"TC-TRUST-0103\", \"the line names what traded LIVE and is not measured\",\n      \"Not measured yet (traded LIVE): \" in line and \"2 leg(s)\" in line and \"1 leg(s)\" in line, line)\ncheck(\"TC-TRUST-0103\", \"nothing outside the bridge: no such line\", \"Not measured\" not in TJ.line_for(base))\nstate = {\"admin\": True}\nTJ.is_admin = lambda: state[\"admin\"]\nTJ._notify = lambda t: None\nrec = ROOT / \"rec.db\"\nc = sqlite3.connect(rec)\nc.execute(\"CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INT, open REAL, high REAL, low REAL, close REAL, expiry TEXT)\")\nc.commit()\nc.close()\nTJ._recorder = lambda: rec\nc = sqlite3.connect(kit / \"db\" / \"app.db\")\nc.execute(\"DELETE FROM trades WHERE strategy_id='IC_V2'\")       # this bare table has no leg columns to read\nc.commit()\nc.close()\nr = TJ.import_kit(kit, \"2026-12-16\", \"2026-12-17\", source=\"kit-t\", label=\"T\", replay=lambda *a: {\"legs\": [], \"notes\": []})\nfrom app.trust import trust_store as TS  # noqa: E402\ngot = {x[\"source\"]: x for x in TS.sources()}\ncheck(\"TC-TRUST-0103\", \"a stored run carries it for the Trust tab\",\n      r[\"state\"] == \"ok\" and got[\"kit-t\"][\"summary\"].get(\"uncovered\") == {\"TSG_V2\": 2, \"HA_V1\": 1}, (r, got.get(\"kit-t\")))\n\n# ── TC-TRUST-0104: the import route ──\nprint(\"import route\")\ncalls = []\nTJ.import_async = lambda folder, a, b, source, label: calls.append((str(folder), a, b, source, label)) or True\nok = {\"folder\": str(kit), \"d_from\": \"2026-12-16\", \"d_to\": \"2026-12-17\", \"label\": \"Mac / January!\"}\nres = R.import_kit(dict(ok))\ncheck(\"TC-TRUST-0104\", \"a kit folder starts an import under a source name made from its label\",\n      res[\"started\"] is True and res[\"source\"] == \"kit-mac-january\" and calls == [(str(kit), \"2026-12-16\", \"2026-12-17\", \"kit-mac-january\", \"Mac January\")],\n      (res, calls))\nbad = [dict(ok, folder=str(ROOT)), dict(ok, folder=\"kit\"), dict(ok, folder=\"\"), dict(ok, d_from=\"x\"), dict(ok, label=\" \"),\n       dict(ok, d_from=\"2026-12-18\")]\ncheck(\"TC-TRUST-0104\", \"no db/app.db, a relative path, a bad day, no name or from after to: refused, nothing starts\",\n      [code(R.import_kit, b) for b in bad] == [400] * 6 and len(calls) == 1, [code(R.import_kit, b) for b in bad])\nstate[\"admin\"] = False\ncheck(\"TC-TRUST-0104\", \"a standard licence is refused\", code(R.import_kit, dict(ok)) == 403 and len(calls) == 1)\nstate[\"admin\"] = True\n\n# ── TC-TRUST-0105: one at a time ──\nprint(\"one at a time\")\nimport importlib  # noqa: E402\nimportlib.reload(TJ)\nTJ.is_admin = lambda: True\ngate = {\"go\": False, \"n\": 0}\n\n\ndef slow(*a, **k):\n    gate[\"n\"] += 1\n    while not gate[\"go\"]:\n        time.sleep(0.01)\n\n\nTJ.import_kit = slow\na = TJ.import_async(kit, \"2026-12-16\", \"2026-12-17\", \"kit-x\", \"X\")\nb = TJ.import_async(kit, \"2026-12-16\", \"2026-12-17\", \"kit-x\", \"X\")\nc2 = TJ.run_async()\ncheck(\"TC-TRUST-0105\", \"while an import runs, a second import and a run start nothing\", a is True and b is False and c2 is False)\ngate[\"go\"] = True\nfor _ in range(300):\n    if not TJ.is_running():\n        break\n    time.sleep(0.01)\ncheck(\"TC-TRUST-0105\", \"it ran once and the flag clears\", gate[\"n\"] == 1 and not TJ.is_running())\n\nshutil.rmtree(ROOT, ignore_errors=True)\nprint(f\"\\n{PASSES[0]} passed, {len(FAILS)} failed\")\nif FAILS:\n    for x in FAILS:\n        print(\"  FAILED:\", x)\n    sys.exit(1)\nprint(\"ALL PASSED\")\n"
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
    home = tempfile.mkdtemp(prefix="trust_widen_")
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
print(f"ok {FENCE} applied. Commit backend/app/trust/, frontend/src/components/analytics/TrustPanel.jsx, "
      "REPO_MAP.md and scripts/regression/MASTER_SUITE.md.")
