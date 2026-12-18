#!/usr/bin/env python3
# apply_gap_risk_monthly.py — fence GAP_RISK_MONTHLY_20261218 (parent: GAP_RISK_20261218)
# 18 Dec 2026 (TD-289, found before release). The evening gap-risk line left out a contract that expires
# today only when the contract's name carries its day (a weekly). In the month's last week the contract is
# named by month (NIFTY26DEC25800CE), so on that expiry day legs about to expire at 15:30 would have been
# counted as carried overnight. Now the expiry day is read from the exchange's contract list the app already
# keeps (~/.scalp-app/state/instruments.csv, refreshed daily); the day in the name is the fallback, and a
# contract with no known day is still counted (the safe side: risk shown, never hidden).
# Tests: backend/app/risk/test_gap_risk.py TC-GAPRISK-0022.
# Run: python3 apply_gap_risk_monthly.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "GAP_RISK_MONTHLY_20261218"
PARENTS = {"backend/app/risk/gap_risk.py": "GAP_RISK_20261218",
           "backend/app/risk/test_gap_risk.py": "GAP_RISK_20261218"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_gap_risk_monthly.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/risk"]
EDITS = {
 "backend/app/risk/gap_risk.py": [
  [
   "def _cfg(sid: str) -> dict:\n",
   "# ── GAP_RISK_MONTHLY_20261218 ── the expiry day of a contract, from the exchange's contract list the app keeps\n# (~/.scalp-app/state/instruments.csv, refreshed daily). A contract of the month's last week is named by month\n# (NIFTY26DEC25800CE): its name has no day, so without this it was counted as carried on its own expiry day.\n_LISTED: dict = {\"key\": None, \"map\": {}}\n\n\ndef _listed_expiry(symbol: str) -> Optional[date]:\n    \"\"\"Expiry day of a NIFTY option as the exchange lists it; None when the list or the contract is not there.\"\"\"\n    try:\n        import csv\n        from app.fetcher.zerodha_instruments import INSTRUMENTS_PATH\n        p = Path(INSTRUMENTS_PATH)\n        key = (str(p), p.stat().st_mtime)\n        if _LISTED[\"key\"] != key:\n            m = {}\n            with open(p, newline=\"\", encoding=\"utf-8\") as f:\n                for r in csv.DictReader(f):\n                    if r.get(\"name\") == UNDERLYING and r.get(\"instrument_type\") in (\"CE\", \"PE\"):\n                        try:\n                            m[r[\"tradingsymbol\"]] = date.fromisoformat(str(r.get(\"expiry\") or \"\")[:10])\n                        except Exception:\n                            continue\n            _LISTED.update(key=key, map=m)\n        return _LISTED[\"map\"].get(symbol)\n    except Exception:\n        return None\n\n\ndef _cfg(sid: str) -> dict:\n"
  ],
  [
   "            settings: Optional[dict] = None) -> dict:\n    \"\"\"The open legs of one book that will be carried tonight, and what a gap does to them. Never raises.\"\"\"\n",
   "            settings: Optional[dict] = None, expiry_of: Optional[Callable] = None) -> dict:\n    \"\"\"The open legs of one book that will be carried tonight, and what a gap does to them. Never raises.\"\"\"\n    expiry_of = expiry_of or _listed_expiry          # ── GAP_RISK_MONTHLY_20261218 ──\n"
  ],
  [
   "            if p[\"expiry\"] is not None and p[\"expiry\"] <= today:\n",
   "            try:                                     # ── GAP_RISK_MONTHLY_20261218 ── the listed day first, the day in the name next\n                ex = expiry_of(sym) or p[\"expiry\"]\n            except Exception:\n                ex = p[\"expiry\"]\n            if ex is not None and ex <= today:\n"
  ]
 ],
 "backend/app/risk/test_gap_risk.py": [
  [
   "    # ── TC-GAPRISK-0007 ── gaps in what can be read are named, never guessed silently\n",
   "    # ── TC-GAPRISK-0022 ── ── GAP_RISK_MONTHLY_20261218 ── a contract named by month, on its own expiry day\n    from datetime import date as _date\n    mrows = [(\"VET_V1\", [leg(\"NIFTY26DEC25800CE\", True, 65), leg(\"NIFTY27JAN25800CE\", True, 65)], None)]\n    mpx = {\"NIFTY26DEC25800CE\": 12.0, \"NIFTY27JAN25800CE\": 300.0}\n    listed = {\"NIFTY26DEC25800CE\": _date(2026, 12, 29), \"NIFTY27JAN25800CE\": _date(2027, 1, 26)}\n\n    def mrun(day, exp):\n        return GR.collect(\"LIVE\", ts(day, \"15:20\"), read=lambda t: mrows, mark=lambda s, t: mpx.get(s), spot=lambda: 25900.0,\n                          cfg_for=lambda sid: CFG.get(sid, {}), settings={}, expiry_of=exp)\n\n    on = mrun(\"2026-12-29\", listed.get)\n    check(\"TC-GAPRISK-0022\", \"on its expiry day the month's contract is left out, next month's stays\", [x[\"symbol\"] for x in on[\"legs\"]] == [\"NIFTY27JAN25800CE\"]\n          and on[\"skipped\"] == [{\"strategy_id\": \"VET_V1\", \"symbol\": \"NIFTY26DEC25800CE\", \"why\": \"expires today\"}], (on[\"legs\"], on[\"skipped\"]))\n    check(\"TC-GAPRISK-0022\", \"the day before, both are carried\", len(mrun(\"2026-12-28\", listed.get)[\"legs\"]) == 2)\n    check(\"TC-GAPRISK-0022\", \"no contract list: it is counted (risk shown, never hidden)\", len(mrun(\"2026-12-29\", lambda s: None)[\"legs\"]) == 2)\n    check(\"TC-GAPRISK-0022\", \"a failing lookup falls back to the day in the name\", len(mrun(\"2026-12-29\", lambda s: 1 / 0)[\"legs\"]) == 2\n          and len(run([(\"IC_V4\", [leg(\"NIFTY26D1825800CE\", True, 65)], None)], px={\"NIFTY26D1825800CE\": 10.0})[\"legs\"]) == 0)\n    moved = GR.collect(\"LIVE\", ts(\"2026-12-17\", \"15:20\"), read=lambda t: [(\"IC_V4\", [leg(\"NIFTY26D1825800CE\", True, 65)], None)], mark=lambda s, t: 10.0,\n                       spot=lambda: 25900.0, cfg_for=lambda sid: CFG.get(sid, {}), settings={}, expiry_of=lambda s: _date(2026, 12, 17))\n    check(\"TC-GAPRISK-0022\", \"a listed day earlier than the name's (expiry moved for a holiday) wins\", not moved[\"legs\"] and moved[\"skipped\"][0][\"why\"] == \"expires today\", moved)\n    from app.fetcher import zerodha_instruments as ZI\n    check(\"TC-GAPRISK-0022\", \"the list lives under the throw-away home here, and a missing list reads as 'not known'\", str(ROOT) in str(ZI.INSTRUMENTS_PATH)\n          and GR._listed_expiry(\"NIFTY26DEC25800CE\") is None, ZI.INSTRUMENTS_PATH)\n    ZI.INSTRUMENTS_PATH.parent.mkdir(parents=True, exist_ok=True)\n    ZI.INSTRUMENTS_PATH.write_text(\"instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\\n\"\n                                   \"1,1,NIFTY26DEC25800CE,NIFTY,0.0,2026-12-29,25800.0,0.05,65,CE,NFO-OPT,NFO\\n\"\n                                   \"2,2,NIFTY26DECFUT,NIFTY,0.0,2026-12-29,0,0.05,65,FUT,NFO-FUT,NFO\\n\"\n                                   \"3,3,BANKNIFTY26DEC55000CE,BANKNIFTY,0.0,2026-12-29,55000.0,0.05,30,CE,NFO-OPT,NFO\\n\"\n                                   \"4,4,NIFTY27JAN25800PE,NIFTY,0.0,not-a-date,25800.0,0.05,65,PE,NFO-OPT,NFO\\n\", encoding=\"utf-8\")\n    check(\"TC-GAPRISK-0022\", \"the real reader: a NIFTY option's listed day; futures, other indexes and a bad date are not known\",\n          GR._listed_expiry(\"NIFTY26DEC25800CE\") == _date(2026, 12, 29) and GR._listed_expiry(\"NIFTY26DECFUT\") is None\n          and GR._listed_expiry(\"BANKNIFTY26DEC55000CE\") is None and GR._listed_expiry(\"NIFTY27JAN25800PE\") is None)\n    real = GR.collect(\"LIVE\", ts(\"2026-12-29\", \"15:20\"), read=lambda t: mrows, mark=lambda s, t: mpx.get(s), spot=lambda: 25900.0, cfg_for=lambda sid: CFG.get(sid, {}), settings={})\n    check(\"TC-GAPRISK-0022\", \"and collect uses it by default\", [x[\"symbol\"] for x in real[\"legs\"]] == [\"NIFTY27JAN25800CE\"], real[\"legs\"])\n    ZI.INSTRUMENTS_PATH.unlink()\n\n    # ── TC-GAPRISK-0007 ── gaps in what can be read are named, never guessed silently\n"
  ],
  [
   "# backend/app/risk/test_gap_risk.py — ── GAP_RISK_20261218 ── (TD-289) TC-GAPRISK-0001…0021\n",
   "# backend/app/risk/test_gap_risk.py — ── GAP_RISK_20261218 ── (TD-289) TC-GAPRISK-0001…0022\n"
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
    home = tempfile.mkdtemp(prefix="gap_risk_monthly_")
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
print(f"ok {FENCE} applied. Commit backend/app/risk/gap_risk.py, backend/app/risk/test_gap_risk.py and this script.")
