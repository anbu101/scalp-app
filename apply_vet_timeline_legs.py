#!/usr/bin/env python3
# apply_vet_timeline_legs.py — fence VET_TIMELINE_LEGS_20261218 (parents: ALERT_STRATEGY_INFER_20261127, KITE_ATTN_HOURS_20261218)
# 18 Dec 2026 (TD-285): Velvet's Timeline lines said only "Velvet 2-leg entry" / "Velvet 2-leg exit FLIP · P&L".
# They now read like Timberwolf's: which leg was sold, its qty and price, and its hedge.
#   Entry: "Velvet entry SELL NIFTY26D2225750PE 65 @ 205.50 · hedge BUY NIFTY26D2224700PE 65 @ 4.00"
#   Exit:  "Velvet exit SELL NIFTY26D2225650CE 65 @ 160.35 FLIP · hedge exit @1.70 · P&L +9,776"
# Fleet Monitor only (monitor_server/store.py; the app already sends the legs). Stored Velvet lines are rewritten
# once at start-up (store.backfill_summaries). Other baskets (Icefield, Icarus, …) keep their "N-leg" line.
# Tests: TC-MONSRV-0175.
# Run: python3 apply_vet_timeline_legs.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "VET_TIMELINE_LEGS_20261218"
PARENTS = {"monitor_server/store.py": "ALERT_STRATEGY_INFER_20261127",
           "monitor_server/test_monitor_server.py": "KITE_ATTN_HOURS_20261218"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_vet_timeline_legs.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["monitor_server"]
EDITS = {
 "monitor_server/store.py": [
  [
   "# ── ingest ───────────────────────────────────────────────────────────\ndef _summary(kind: str, d: Dict[str, Any]) -> str:\n",
   "# ── ingest ───────────────────────────────────────────────────────────\nMAIN_HEDGE = (\"VET_V1\",)   # ── VET_TIMELINE_LEGS_20261218 ── baskets of one main leg (L1) and its wing (L2)\n\n\ndef _px(v: Any) -> str:\n    try:\n        return f\"{float(v):.2f}\"\n    except (TypeError, ValueError):\n        return \"—\"\n\n\ndef _main_hedge_summary(kind: str, d: Dict[str, Any], name: str) -> Optional[str]:\n    \"\"\"── VET_TIMELINE_LEGS_20261218 ── (TD-285) Velvet's basket in Timberwolf's words: which leg was sold (or\n    bought) and where, and its hedge. Entry: 'Velvet entry SELL NIFTY26D2225750PE 65 @ 205.50 · hedge BUY\n    NIFTY26D2224700PE 65 @ 4.00'. Exit: 'Velvet exit SELL NIFTY26D2225650CE 65 @ 160.35 FLIP · hedge exit\n    @1.70 · P&L +9,776'. None (the old '2-leg' line) for another strategy or a basket without its main leg.\"\"\"\n    if d.get(\"strategy_id\") not in MAIN_HEDGE:\n        return None\n    legs = [x for x in (d.get(\"legs\") or []) if isinstance(x, dict)]\n    main = next((x for x in legs if x.get(\"leg_id\") == \"L1\"), None)\n    if main is None:\n        return None\n    wing = next((x for x in legs if x is not main), None)\n    entry = kind == \"GROUP_ENTRY\"\n    pk = \"entry_price\" if entry else \"exit_price\"\n\n    def leg(x: Dict[str, Any]) -> str:\n        act = str(x.get(\"action\") or \"\").upper()\n        qty = f\" {x['qty']}\" if x.get(\"qty\") else \"\"\n        return f\"{act + ' ' if act in ('BUY', 'SELL') else ''}{x.get('symbol') or '?'}{qty} @ {_px(x.get(pk))}\"\n    out = f\"{name} {'entry' if entry else 'exit'} {leg(main)}\"\n    if not entry and d.get(\"reason\"):\n        out += f\" {d['reason']}\"\n    if wing is not None:\n        out += f\" · hedge {leg(wing)}\" if entry else f\" · hedge exit @{_px(wing.get('exit_price'))}\"\n    if not entry and isinstance(d.get(\"pnl\"), (int, float)):\n        out += f\" · P&L {d['pnl']:+,.0f}\"\n    return out[:300]\n\n\ndef _summary(kind: str, d: Dict[str, Any]) -> str:\n"
  ],
  [
   "        legs = d.get(\"legs\") or []\n        tail = f\" · P&L {d['pnl']:+,.0f}\" if isinstance(d.get(\"pnl\"), (int, float)) else \"\"\n",
   "        legs = d.get(\"legs\") or []\n        mh = _main_hedge_summary(kind, d, name)   # ── VET_TIMELINE_LEGS_20261218 ──\n        if mh:\n            return mh\n        tail = f\" · P&L {d['pnl']:+,.0f}\" if isinstance(d.get(\"pnl\"), (int, float)) else \"\"\n"
  ],
  [
   "    except Exception:\n        return data\n\n\n",
   "    except Exception:\n        return data\n\n\ndef backfill_summaries() -> int:\n    \"\"\"── VET_TIMELINE_LEGS_20261218 ── once at start-up: stored Velvet baskets get today's line (Timeline,\n    feed). Idempotent (only rows whose line differs); returns rows updated.\"\"\"\n    n = 0\n    with conn() as c:\n        rows = c.execute(\"SELECT id, kind, summary, data FROM events WHERE kind IN ('GROUP_ENTRY','GROUP_EXIT')\"\n                         f\" AND strategy_id IN ({','.join('?' * len(MAIN_HEDGE))})\", MAIN_HEDGE).fetchall()\n        for r in rows:\n            try:\n                s = _summary(r[\"kind\"], json.loads(r[\"data\"] or \"{}\"))\n            except Exception:\n                continue\n            if s and s != r[\"summary\"]:\n                c.execute(\"UPDATE events SET summary=? WHERE id=?\", (s, r[\"id\"]))\n                n += 1\n    return n\n\n\n"
  ]
 ],
 "monitor_server/server.py": [
  [
   "    store.backfill_strategies()   # ── ALERT_STRATEGY_INFER_20261127 ──\n    watcher.init()             # ── FLEET_WATCH_20261127 ── (TD-112) offline / daily summary / reminders\n",
   "    store.backfill_strategies()   # ── ALERT_STRATEGY_INFER_20261127 ──\n    store.backfill_summaries()    # ── VET_TIMELINE_LEGS_20261218 ── Velvet's basket lines in Timberwolf's words\n    watcher.init()             # ── FLEET_WATCH_20261127 ── (TD-112) offline / daily summary / reminders\n"
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "      (n_bf, n_bf2, old_row))\nal_all = ad.get(\"/alerts?days=1\").text\n",
   "      (n_bf, n_bf2, old_row))\n\n# ── VET_TIMELINE_LEGS_20261218 ── (TD-285) Velvet's basket in Timberwolf's words (the 17 Dec payloads)\nVET_IN = {\"strategy_id\": \"VET_V1\", \"codename\": \"Velvet\", \"expiry\": \"2026-12-22\", \"lots\": 1, \"reason\": None, \"pnl\": None,\n          \"legs\": [{\"leg_id\": \"L1\", \"action\": \"SELL\", \"opt_type\": \"PE\", \"symbol\": \"NIFTY26D2225750PE\", \"qty\": 65,\n                    \"entry_price\": 205.5, \"exit_price\": None},\n                   {\"leg_id\": \"L2\", \"action\": \"BUY\", \"opt_type\": \"PE\", \"symbol\": \"NIFTY26D2224700PE\", \"qty\": 65,\n                    \"entry_price\": 4.0, \"exit_price\": None}]}\nVET_OUT = {\"strategy_id\": \"VET_V1\", \"codename\": \"Velvet\", \"expiry\": \"2026-12-22\", \"reason\": \"FLIP\", \"pnl\": 9776.0,\n           \"legs\": [{\"leg_id\": \"L1\", \"action\": \"SELL\", \"opt_type\": \"CE\", \"symbol\": \"NIFTY26D2225650CE\", \"qty\": 65,\n                     \"entry_price\": 312.6, \"exit_price\": 160.35},\n                    {\"leg_id\": \"L2\", \"action\": \"BUY\", \"opt_type\": \"CE\", \"symbol\": \"NIFTY26D2227050CE\", \"qty\": 65,\n                     \"entry_price\": 3.55, \"exit_price\": 1.7}]}\nICE = {\"strategy_id\": \"IC_V4\", \"codename\": \"Icefield\", \"legs\": [{\"leg_id\": f\"L{i}\", \"action\": \"SELL\", \"symbol\": \"X\"} for i in range(4)]}\ns_in, s_out = store._summary(\"GROUP_ENTRY\", VET_IN), store._summary(\"GROUP_EXIT\", VET_OUT)\ns_main_only = store._summary(\"GROUP_EXIT\", {**VET_OUT, \"legs\": VET_OUT[\"legs\"][:1]})\nwith store.conn() as c:\n    c.execute(\"INSERT INTO events (device_key, epoch, seq, ts, received_at, kind, strategy_id, codename, summary, data)\"\n              \" VALUES (?,?,?,?,?,?,?,?,?,?)\", (\"KEY-RAVI\", \"OLDV\", 1, now, now, \"GROUP_EXIT\", \"VET_V1\", \"Velvet\",\n                                                 \"Velvet 2-leg exit FLIP · P&L +9,776\", _json.dumps(VET_OUT)))\nn_vs, n_vs2 = store.backfill_summaries(), store.backfill_summaries()\nwith store.conn() as c:\n    old_vet = c.execute(\"SELECT summary FROM events WHERE epoch='OLDV'\").fetchone()[0]\ncheck(\"TC-MONSRV-0175 Velvet's basket reads like Timberwolf: entry names the sold leg, qty and price and its hedge; \"\n      \"exit names the main leg's exit price and reason, the hedge's exit and the P&L; a stored line is rewritten once \"\n      \"at start-up; another basket (Icefield) keeps its N-leg line\",\n      s_in == \"Velvet entry SELL NIFTY26D2225750PE 65 @ 205.50 · hedge BUY NIFTY26D2224700PE 65 @ 4.00\"\n      and s_out == \"Velvet exit SELL NIFTY26D2225650CE 65 @ 160.35 FLIP · hedge exit @1.70 · P&L +9,776\"\n      and s_main_only == \"Velvet exit SELL NIFTY26D2225650CE 65 @ 160.35 FLIP · P&L +9,776\"\n      and store._summary(\"GROUP_ENTRY\", ICE) == \"Icefield 4-leg entry\"\n      and n_vs >= 1 and n_vs2 == 0 and old_vet == s_out and \"store.backfill_summaries()\" in (HERE / \"server.py\").read_text(),\n      (s_in, s_out, s_main_only, n_vs, n_vs2, old_vet))\nal_all = ad.get(\"/alerts?days=1\").text\n"
  ]
 ]
}
NEW = {}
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
    home = tempfile.mkdtemp(prefix="vet_tl_legs_")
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
print(f"ok {FENCE} applied. Commit monitor_server/; then deploy the Fleet Monitor (monitor_server/deploy-monitor.command). No app release is needed.")
