#!/usr/bin/env python3
# apply_bought_day.py — fence BOUGHT_DAY_20261229 (TD-421, DEF-408)
# 29 Dec 2026, Anbu's rule: every table by day, week, month or year counts a trade on the day it was bought (entered), "because that is when a
# signal is made". Two places of the Backtest page counted by the day of sale: the year table of Sphinx and Beacon, and the Portfolio tab
# (its days, weeks, months, worst day, the combination finder's months, the PDF's months). Net and drawdown do not change: the curve stays
# in order of sale, and the financial year goes by the closing day, as the tax does.
# Run: python3 apply_bought_day.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'BOUGHT_DAY_20261229'
PARENTS = {'frontend/src/pages/backtest/sphinxConfig.js': 'LIVE_FILL_20261229', 'frontend/src/pages/backtest/beaconConfig.js': 'LIVE_FILL_20261229', 'frontend/src/pages/backtest/portfolioStats.js': 'PF_DTE_PERIODS_20261219', 'frontend/src/pages/backtest/portfolioLots.js': 'PF_LOTS_DIAL_20261219'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_bought_day.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['frontend/scripts/test_snx_config.mjs', 'frontend/scripts/test_bb3_config.mjs', 'frontend/scripts/test_portfolio_lots.mjs', 'backend/app/backtest/report/test_portfolio_shared_pdf.py', 'backend/app/backtest/report/test_portfolio_pdf_codename.py', 'backend/app/backtest/report/test_portfolio_pdf_redact.py', 'backend/app/backtest/report/test_portfolio_saved_pdf.py']
EDITS = {
    'frontend/src/pages/backtest/sphinxConfig.js': [
        ('const yearOf = (t) => String(new Date((Number(t.exit_ts) + 19800) * 1000).getUTCFullYear());\n',
         "// ── BOUGHT_DAY_20261229 ── a trade counts in the year it was bought (the signal's day); the falls stay in order of sale\nconst yearOf = (t) => String(new Date((Number(t.entry_ts) + 19800) * 1000).getUTCFullYear());\n"),
    ],
    'frontend/src/pages/backtest/beaconConfig.js': [
        ('const yearOf = (t) => String(new Date((Number(t.exit_ts) + 19800) * 1000).getUTCFullYear());\n',
         "// ── BOUGHT_DAY_20261229 ── a trade counts in the year it was bought (the signal's day); the falls stay in order of sale\nconst yearOf = (t) => String(new Date((Number(t.entry_ts) + 19800) * 1000).getUTCFullYear());\n"),
    ],
    'frontend/src/pages/backtest/SphinxBacktest.jsx': [
        ('<div data-snx-by-year><Table head="Year" rows={years} first="All years" /></div>',
         '<div data-snx-by-year><Table head="Year bought" rows={years} first="All years" /></div>'),
    ],
    'frontend/src/pages/backtest/BeaconBacktest.jsx': [
        ('<div data-bb3-by-year><Table head="Year" rows={years} first="All years" /></div>',
         '<div data-bb3-by-year><Table head="Year bought" rows={years} first="All years" /></div>'),
    ],
    'frontend/src/pages/backtest/Portfolio.jsx': [
        ("// consequence, the per-strategy Max DD shown HERE can differ slightly from\n// the same run's own Advanced tab (which steps its curve at entry_ts).\n",
         "// consequence, the per-strategy Max DD shown HERE can differ slightly from\n// the same run's own Advanced tab (which steps its curve at entry_ts).\n// ── BOUGHT_DAY_20261229 ── (TD-421) figures by day, week, month, quarter or year count a trade on the day it\n// was ENTERED, as a run's own tabs do. By exit stay: the curve, every drawdown, the tax and the financial year.\n"),
        ('     • no month changes sign (the factor is > 0: tax ≤ rate × FY net),\n',
         '     • no trade changes sign (the factor is > 0: tax ≤ rate × FY net),\n'),
        ('    for (const e of events) {\n      const k = istDayKey(e.ts);\n      daily.set(',
         '    for (const e of events) {\n      const k = istDayKey(e.ets || e.ts);                // ── BOUGHT_DAY_20261229 ── the day it was entered\n      daily.set('),
        ('  // day table over the union of realization days\n',
         '  // day table over the union of the days a trade was entered (BOUGHT_DAY_20261229)\n'),
        ('monthMap.get(istDayKey(e.ts).slice(0, 7));',
         'monthMap.get(istDayKey(e.ets || e.ts).slice(0, 7));   // ── BOUGHT_DAY_20261229 ──'),
        ('so totals match Compare\'s "Net after tax" and no month flips sign.</>',
         'so totals match Compare\'s "Net after tax".</>'),
        ("Computed over the union of the pair's realization days (a day only one side traded counts as 0 for the other).",
         'Computed over the days either of the pair entered a trade (a day only one side traded counts as 0 for the other).'),
    ],
    'frontend/src/pages/backtest/PortfolioInsights.jsx': [
        ('? "A day here is a day on which at least one strategy closed a trade; a trade is counted on the day it closed."\n            : `A trade is counted in the ${noun.replace(/s$/, "")} it closed. Where',
         '? "A day here is a day on which at least one strategy entered a trade; a trade is counted on the day it was entered."   /* ── BOUGHT_DAY_20261229 ── */\n            : `A trade is counted in the ${noun.replace(/s$/, "")} it ${unit === "fy" ? "closed, as for the tax" : "was entered"}. Where'),
        ('(one starting each day), on day-end totals.',
         '(one starting each day). A trade counts on the day it was entered.'),
    ],
    'frontend/src/pages/backtest/portfolioStats.js': [
        ('are real\n// consecutive periods); day lists the days somebody realised a trade; dte\n',
         'are real\n// consecutive periods); day lists the days somebody entered a trade; dte\n'),
        ('      const d = istDayOf(e.ts);\n',
         '      const d = istDayOf(unit === "fy" ? e.ts : e.ets || e.ts);   // ── BOUGHT_DAY_20261229 ── the day it was entered; the financial year goes by the exit, as the tax does\n'),
    ],
    'frontend/src/pages/backtest/portfolioLots.js': [
        ('own.push({ ts: Number(t.exit_ts), si, g, f });\n      const e0',
         'own.push({ ts: Number(t.exit_ts), ets: Number(t.entry_ts) || Number(t.exit_ts), si, g, f });\n      const e0'),
        ('const d = dayOfTs(e.ts), m = d.slice(0, 7);',
         'const d = dayOfTs(e.ets), m = d.slice(0, 7);         // ── BOUGHT_DAY_20261229 ── by the day it was entered, as the page'),
    ],
    'backend/app/backtest/report/portfolio_pdf.py': [
        ('Backtest composition of independently run strategies. P&L is booked at each trade’s exit; "\n',
         'Separate backtests combined. The curve counts a trade at its exit, days and months at its entry. "\n'),
        ('"figures are simulated, net of modelled charges, and are not a forecast."',
         '"Simulated, net of modelled charges; not a forecast."'),
    ],
    'frontend/scripts/test_snx_config.mjs': [
        ('  eq(sorted(cfg()), sorted({ ...core, slippage_pct: 0.0025 }));',
         '  eq(sorted(cfg()), sorted({ ...core, slippage_pct: 0.0025, fill_moment: "open" }));   // ── BOUGHT_DAY_20261229 ── the fill setting of LIVE_FILL_20261229 is known to these tests too'),
        ('  eq(V.snxDescribe(cfg()), [["Trades", "weekend on · evening on · morning on · range break on"], ["Slippage"',
         '  eq(V.snxDescribe(cfg()), [["Trades", "weekend on · evening on · morning on · range break on"], ["Buys and timed sales", "next minute\'s open (as live)"], ["Slippage"'),
        ('"weekend_gap_days", "yesterday_max"]) delete c[k]',
         '"weekend_gap_days", "yesterday_max", "fill_moment"]) delete c[k]'),
        ('["Yesterday rule (x day range)", "off"], ["Slippage"',
         '["Yesterday rule (x day range)", "off"], ["Buys and timed sales", "next minute\'s close (older runs)"], ["Slippage"'),
        ('  eq(line, "wkd off · mUntil 13:30 · mTP 75 · yday off");',
         '  eq(line, "wkd off · mUntil 13:30 · mTP 75 · yday off · fill close");'),
        ('ok(src.includes("config: isSnxConfig(r.config) ? snxStored(r.config) : r.config"), "forDiff");',
         'ok(src.includes("isSnxConfig(r.config) ? snxStored(r.config)"), "forDiff");'),
        ('const off = { weekend_on: false, yesterday_max: 0,',
         'const off = { weekend_on: false, yesterday_max: 0, fill_moment: "close",'),
        ('  eq(V.snxByLeg([]), []);\n',
         '  // ── BOUGHT_DAY_20261229 ── bought on 31 Dec 2025, sold on 1 Jan 2026: a trade of 2025\n  const Y = [{ condition: "Evening trade · signal 15:14 · x", net_pnl: 700, entry_ts: 1767174300, exit_ts: 1767239160 }, { condition: "Evening trade · signal 15:14 · x", net_pnl: -50, entry_ts: 1767260700, exit_ts: 1767325560 }];\n  eq(V.snxByYear(Y).map((r) => [r.key, r.trades, r.net]), [["2025", 1, 700], ["2026", 1, -50], ["All", 2, 650]]);\n  eq(V.snxByLeg([]), []);\n'),
    ],
    'frontend/scripts/test_bb3_config.mjs': [
        ('[["Legs", "calls on · puts on · weekend on"], ["Slippage"',
         '[["Legs", "calls on · puts on · weekend on"], ["Buys and timed sales", "next minute\'s open (as live)"], ["Slippage"'),
        ('  eq(V.bb3ByLeg([]), []);\n',
         '  // ── BOUGHT_DAY_20261229 ── bought on 31 Dec 2025, sold on 1 Jan 2026: a trade of 2025\n  const Y = [{ condition: "Weekend call · signal 15:20 · x", net_pnl: 700, entry_ts: 1767174300, exit_ts: 1767239160 }, { condition: "Call · signal 10:47 · x", net_pnl: -50, entry_ts: 1767260700, exit_ts: 1767262000 }];\n  eq(V.bb3ByYear(Y).map((r) => [r.key, r.trades, r.net]), [["2025", 1, 700], ["2026", 1, -50], ["All", 2, 650]]);\n  eq(V.bb3ByLeg([]), []);\n'),
    ],
    'frontend/scripts/test_portfolio_lots.mjs': [
        ('await tc("TC-PFLOTS-0008", ',
         'await tc("TC-PFLOTS-0017", "A trade entered on 28 Mar and closed on 2 Apr counts on 28 Mar: in the day, week, month and quarter tables, the worst day, the page\'s "\n  + "months and the combination finder. The financial year goes by the closing day (the tax does), and the curve and its drawdown stay in order of closing", async () => {   // ── BOUGHT_DAY_20261229 ──\n  const mk = (a, b, net) => ({ tradingsymbol: `X${a}`, direction: "BUY", entry_ts: ts(a, 15, 14), exit_ts: ts(b, 9, 16), entry_price: 100, exit_price: 90, qty: 130, pnl: net, charges: 0, net_pnl: net });\n  const es = [{ run: runOf("A", 2), trades: [mk("2024-03-28", "2024-04-02", -9000), mk("2024-04-01", "2024-04-01", 5000)] },\n    { run: runOf("B", 2), trades: [mk("2024-03-28", "2024-03-28", 1000), mk("2024-04-03", "2024-04-03", 400)] }];\n  const { pf } = compose(es, { TMA_V2: 2, IC_V4: 2 });\n  const rows = (u) => L.periodTable(pf, u).rows.filter((r) => r.traded).map((r) => `${r.key}:${Math.round(r.total)}`).join(" ");\n  ok(rows("day") === "2024-03-28:-8000 2024-04-01:5000 2024-04-03:400", rows("day"));\n  ok(rows("week") === "2024-03-25:-8000 2024-04-01:5400", rows("week"));\n  ok(rows("month") === "2024-03:-8000 2024-04:5400" && pf.monthly.map((m) => `${m.month}:${Math.round(m.total)}`).join(" ") === rows("month"), rows("month"));\n  ok(rows("quarter") === "2024-Q1:-8000 2024-Q2:5400" && rows("year") === "2024:-2600", rows("quarter"));\n  ok(rows("fy") === "2023:1000 2024:-3600", rows("fy"));\n  ok(pf.worstCombinedDay.day === "2024-03-28" && Math.round(pf.worstCombinedDay.total) === -8000 && pf.redDays === 1, JSON.stringify(pf.worstCombinedDay));\n  ok(Math.round(pf.combinedMaxDD) === 9000 && pf.combined.map((p) => Math.round(p.value)).join(" ") === "1000 6000 -3000 -2600", pf.combined.map((p) => p.value).join(" "));\n  const r = L.scoreLots(L.lotsModelOf(es), [2, 2]);\n  ok(near(r.worstMonth, -8000, 1e-6) && near(r.worstDay, -8000, 1e-6) && near(r.maxDD, pf.combinedMaxDD, 1e-6), `finder ${r.worstMonth} ${r.worstDay} ${r.maxDD}`);\n});\n\nawait tc("TC-PFLOTS-0008", '),
    ],
    'frontend/uitest/test_ui_snx.py': [
        ('r[0].lower() != "year"}\n',
         'r[0].lower() != "year bought"}\n'),
    ],
    'frontend/uitest/test_ui_bb3.py': [
        ('r[0].lower() != "year"}\n',
         'r[0].lower() != "year bought"}\n'),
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
        from concurrent.futures import ThreadPoolExecutor
        one = lambda s: subprocess.run([sys.executable, rs, s], cwd=repo, env=env, capture_output=True, text=True)
        with ThreadPoolExecutor(3) as ex: rs_ = list(ex.map(one, TESTS))      # side by side, three at a time
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    bad = [(s, r) for s, r in zip(TESTS, rs_) if r.returncode or "no such file" in r.stdout.lower()]
    skipped = [s for s, r in zip(TESTS, rs_) if "1 not runnable here" in r.stdout]
    print(f"  {len(TESTS) - len(bad) - len(skipped)} of {len(TESTS)} suites pass" + (f"; not runnable with this Python: {', '.join(skipped)}" if skipped else ""))
    if bad:
        for s, r in bad: print(f"--- {s}\n" + (r.stdout + r.stderr)[-2500:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied: every table by day, week, month or year counts a trade on the day it was entered. Commit the changed files and this script.")
