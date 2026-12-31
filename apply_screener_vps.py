#!/usr/bin/env python3
# apply_screener_vps.py — fence SCREENER_VPS_20261231 (TD-435)
# 31 Dec 2026, Anbu, agreed by Dhivakar: the 10-year highs for the stock screener are read on the admin's VPS (17:00, 19:00, 21:30, after the
# market, daily candles only), which never loses its connection. The Mac is the backup from 20:00. Every NSE stock gets its figure, those near
# their high first. No strategy, entry, exit, order or setting is changed. The Fleet Monitor's server needs its own deploy.
# Run: python3 apply_screener_vps.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'SCREENER_VPS_20261231'
PARENTS = {'backend/app/monitor/screener_highs.py': 'STOCK_SCREENER_20261231', 'backend/app/monitor/test_screener_highs.py': 'STOCK_SCREENER_20261231', 'backend/app/api_server.py': 'TRUST_BRIDGE_20261217', 'monitor_server/screener.py': 'SCREENER_FUNDS_20261231', 'monitor_server/test_screener.py': 'STOCK_SCREENER_20261231'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_screener_vps.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['monitor_server/test_screener.py', 'backend/app/monitor/test_screener_highs.py']
EDITS = {
    'backend/app/monitor/screener_highs.py': [
        ("NSE's free history goes back 5 years, Kite's goes back further. So the one Mac that sends the evening reports asks the portal\nwhich stocks it needs (only those near their 52-week high, and each again after four months), reads their daily candles from\nKite, and sends one number per stock: the highest price and its day. No candle is kept here or sent.\n",
         "NSE's free history goes back 5 years, Kite's goes back further. So a machine with a Kite login asks the portal which stocks it\nneeds (those near their 52-week high first, each again after four months), reads their daily candles from Kite, and sends one\nnumber per stock: the highest price and its day. No candle is kept here or sent.\n"),
        ('Never on a VPS, never before 16:00 or on a day\'s trading time: Kite\'s request limit belongs to the trades. At most BUDGET_S an\nevening; what is left waits for the next one. Never raises."""\n',
         '── SCREENER_VPS_20261231 ── (TD-435) The admin\'s VPS does it, 17:00 and two retries, in a thread of its own (a restart never waits for it).\nThe Mac that sends the evening reports is the backup: from 20:00 it reads only what is still missing. Never before 16:00: Kite\'s\nrequest limit belongs to the trades. At most VPS_BUDGET_S / BUDGET_S a run; what is left waits for the next one. Never raises."""\n'),
        ('from __future__ import annotations\n\n',
         'from __future__ import annotations\n\nimport threading\n'),
        ('FROM_HOUR = 16\n',
         'FROM_HOUR = 20                             # the Mac, after the VPS (── SCREENER_VPS_20261231 ── (TD-435))\nVPS_TIMES, VPS_FROM_HOUR, VPS_BUDGET_S = ((17, 0), (19, 0), (21, 30)), 16, 100 * 60\nTRIES, TRY_AGAIN_S = 4, 20                 # the portal restarts, or the line is down for a moment\n_running = threading.Lock()\n'),
        ('        clock: Callable[[], float] = time.monotonic) -> Dict[str, Any]:\n    t0 = clock()\n',
         '        clock: Callable[[], float] = time.monotonic, budget_s: float = BUDGET_S) -> Dict[str, Any]:\n    t0, post_once = clock(), post\n\n    def post(body):\n        for i in range(TRIES):\n            r = post_once(body)\n            if r is not None:\n                return r\n            if i < TRIES - 1:\n                sleep(TRY_AGAIN_S)\n        return None\n'),
        ('        if clock() - t0 > BUDGET_S or failed >= 10:        # ten in a row: Kite does not answer tonight\n',
         '        if clock() - t0 > budget_s or failed >= 10:        # ten in a row: Kite does not answer tonight\n'),
        ('    return {"state": "done" if sent >= len(need) else "part", "sent": sent, "left": len(need) - sent}\n\n\n',
         '    return {"state": "done" if sent >= len(need) else "part", "sent": sent, "left": len(need) - sent}\n\n\ndef _work(at: datetime, budget_s: float) -> Dict[str, Any]:\n    from app.recon.recon_core import trade_kite\n    kite = trade_kite()\n    if kite is None:\n        return {"state": "no Kite login"}\n    out = run(kite, at.date(), budget_s=budget_s)\n    if out["sent"] or out["state"] not in ("done",):\n        from app.event_bus.audit_logger import write_audit_log\n        write_audit_log(f"[SCREENER] 10-year highs for the Fleet Monitor: {out[\'sent\']} sent, {out.get(\'left\', \'?\')} left ({out[\'state\']})")\n    return out\n\n\ndef vps_job(now: Optional[float] = None) -> Dict[str, Any]:\n    """The scheduled run on an admin\'s VPS (VPS_TIMES, Mon-Fri). Starts its own daemon thread and returns at once."""\n    try:\n        from app.trust import trust_job as TJ\n        at = datetime.fromtimestamp(time.time() if now is None else now, TJ.IST)\n        if at.hour < VPS_FROM_HOUR or not TJ.on_vps() or not TJ.is_admin():\n            return {"state": "off"}\n        from app.utils.market_hours import is_trading_day\n        if not is_trading_day(at.date()):\n            return {"state": "off"}\n        if not _running.acquire(blocking=False):\n            return {"state": "running"}\n\n        def go():\n            try:\n                _work(at, VPS_BUDGET_S)\n            except Exception as e:\n                try:\n                    from app.event_bus.audit_logger import write_audit_log\n                    write_audit_log(f"[SCREENER] the 10-year highs were not sent: {type(e).__name__}")\n                except Exception:\n                    pass\n            finally:\n                _running.release()\n        try:\n            threading.Thread(target=go, name="screener-highs", daemon=True).start()\n        except Exception:\n            _running.release()\n            raise\n        return {"state": "started"}\n    except Exception as e:\n        return {"state": "failed", "why": type(e).__name__}\n\n\n'),
        ('    """After the evening\'s reports, on the Mac that sends them."""\n',
         '    """After the evening\'s reports, on the Mac that sends them: the backup of the VPS."""\n'),
        ('        from app.recon.recon_core import trade_kite\n        kite = trade_kite()\n        if kite is None:\n            return {"state": "no Kite login"}\n        out = run(kite, at.date())\n        if out["sent"] or out["state"] not in ("done",):\n            from app.event_bus.audit_logger import write_audit_log\n            write_audit_log(f"[SCREENER] 10-year highs for the Fleet Monitor: {out[\'sent\']} sent, {out.get(\'left\', \'?\')} left ({out[\'state\']})")\n        return out\n',
         '        return _work(at, BUDGET_S)\n'),
    ],
    'backend/app/monitor/test_screener_highs.py': [
        ('# backend/app/monitor/test_screener_highs.py — ── STOCK_SCREENER_20261231 ── (TD-434) TC-SCREEN-0029…0034\n',
         '# backend/app/monitor/test_screener_highs.py — ── STOCK_SCREENER_20261231 ── (TD-434) TC-SCREEN-0029…0034, 0037…0041\n'),
        ('def test_tc_screen_0034_off_before_four_and_on_other_machines(monkeypatch):\n',
         'def at(h, m=30, day=31):\n    return datetime(2026, 12, day, h, m, tzinfo=IST).timestamp()\n\n\ndef test_tc_screen_0034_the_mac_is_the_backup_from_20(monkeypatch):\n'),
        ('    assert H.evening(datetime(2026, 12, 31, 15, 50, tzinfo=IST).timestamp()) == {"state": "off"}\n',
         '    assert H.evening(at(17)) == {"state": "off"} and H.evening(at(19, 59)) == {"state": "off"}\n'),
        ('    assert H.evening(datetime(2026, 12, 31, 17, 30, tzinfo=IST).timestamp()) == {"state": "off"}\n',
         '    assert H.evening(at(20)) == {"state": "off"}\n'),
        ('    assert H.evening(datetime(2026, 12, 31, 17, 30, tzinfo=IST).timestamp()) == {"state": "no Kite login"}\n',
         '    assert H.evening(at(20)) == {"state": "no Kite login"}\n\n\ndef test_tc_screen_0037_the_portal_is_away_for_a_minute():\n    good, got = portal(["AAA"])\n    n = iter(range(100))\n\n    def post(body):\n        return None if next(n) in (0, 1, 4) else good(body)\n    waits = []\n    assert H.run(Kite(), T, post=post, sleep=waits.append) == {"state": "done", "sent": 1, "left": 0}\n    assert waits.count(H.TRY_AGAIN_S) == 3\n    waits.clear()\n    assert H.run(Kite(), T, post=lambda b: None, sleep=waits.append)["state"] == "no answer" and len(waits) == H.TRIES - 1\n\n\ndef _vps(monkeypatch, vps=True, admin=True):\n    from app.trust import trust_job\n    monkeypatch.setattr(trust_job, "on_vps", lambda: vps)\n    monkeypatch.setattr(trust_job, "is_admin", lambda: admin)\n\n\ndef test_tc_screen_0038_only_an_admins_vps_after_four_on_a_trading_day(monkeypatch):\n    monkeypatch.setattr(H, "_work", lambda *a: 1 / 0)\n    _vps(monkeypatch, vps=False)\n    assert H.vps_job(at(17)) == {"state": "off"}\n    _vps(monkeypatch, admin=False)\n    assert H.vps_job(at(17)) == {"state": "off"}\n    _vps(monkeypatch)\n    assert H.vps_job(at(15, 59)) == {"state": "off"}\n    assert H.vps_job(at(17, day=27)) == {"state": "off"}             # a Sunday\n    assert all(h >= H.VPS_FROM_HOUR for h, _ in H.VPS_TIMES)\n\n\ndef test_tc_screen_0039_one_run_at_a_time_and_nobody_waits_for_it(monkeypatch):\n    import threading\n    _vps(monkeypatch)\n    go_on, seen, done = threading.Event(), [], threading.Event()\n\n    def work(when, budget):\n        seen.append((when.hour, budget, threading.current_thread().daemon))\n        go_on.wait(20)\n        done.set()\n        raise RuntimeError("Kite is away")\n    monkeypatch.setattr(H, "_work", work)\n    assert H.vps_job(at(17)) == {"state": "started"}\n    assert H.vps_job(at(19)) == {"state": "running"}\n    go_on.set()\n    assert done.wait(20) and H._running.acquire(timeout=20)          # free again, also after a failure\n    H._running.release()\n    assert seen == [(17, H.VPS_BUDGET_S, True)]\n\n\ndef test_tc_screen_0040_the_time_limit_is_the_callers():\n    post, _ = portal(["AAA"] * 30)\n    t = iter(range(0, 10 ** 7, 100))\n    assert go(Kite(), post, clock=lambda: next(t), budget_s=H.VPS_BUDGET_S)["state"] == "done"\n\n\ndef test_tc_screen_0041_the_job_is_on_the_apps_schedule():\n    from pathlib import Path\n    src = (Path(H.__file__).resolve().parents[1] / "api_server.py").read_text(encoding="utf-8")\n    assert "from app.monitor.screener_highs import vps_job as _highs_job, VPS_TIMES as _HIGHS_TIMES" in src\n    assert \'id=f"screener_highs_{_hh}{_mm:02d}"\' in src\n'),
    ],
    'backend/app/api_server.py': [
        ('            write_audit_log(f"[SYSTEM] backtest-trust evening job NOT scheduled: {_trust_job_err!r}")\n',
         '            write_audit_log(f"[SYSTEM] backtest-trust evening job NOT scheduled: {_trust_job_err!r}")\n        # ── SCREENER_VPS_20261231 ── (TD-435) the 10-year highs for the Fleet Monitor\'s stock screener, on an admin\'s VPS after the market:\n        # daily candles only, in a thread of its own. Anywhere else the job answers "off". Lazy import, own ids.\n        try:\n            from app.monitor.screener_highs import vps_job as _highs_job, VPS_TIMES as _HIGHS_TIMES\n            for _hh, _mm in _HIGHS_TIMES:\n                scheduler.add_job(_highs_job, trigger="cron", day_of_week="mon-fri", hour=_hh, minute=_mm,\n                                  id=f"screener_highs_{_hh}{_mm:02d}", replace_existing=True, timezone="Asia/Kolkata",\n                                  max_instances=1, coalesce=True)\n        except Exception as _highs_err:\n            write_audit_log(f"[SYSTEM] the screener\'s 10-year highs NOT scheduled: {_highs_err!r}")\n'),
    ],
    'monitor_server/screener.py': [
        ("  NSE's 5 years: the admin's Mac reads it from Kite in the evening and sends that one number (POST /api/v1/screener/highs).\n",
         "  NSE's 5 years: the admin's VPS (or Mac) reads it from Kite in the evening and sends that one number (POST /api/v1/screener/highs).\n"),
        ("# ── the 10-year highs, from the admin's Mac ──────────────────────────────────────────────────────────────────────\n",
         "# ── the 10-year highs, from the admin's VPS or Mac ──────────────────────────────────────────────────────────────────────\n"),
        ('    """The stocks near their 52-week high whose 10-year high is not known, or was read too long ago."""\n',
         '    """The stocks whose 10-year high is not known, or was read too long ago: all of them, those near their 52-week high first\n    (── SCREENER_VPS_20261231 ── (TD-435))."""\n'),
        ('        near = [(s["c"] / s["y"], k) for k, s in STATE.items() if s["y"] and s["c"] >= NEAR_HIGH * s["y"]]\n',
         '        near = [(s["c"] / s["y"], k) for k, s in STATE.items() if s["y"]]\n'),
        ('        waiting = sum(1 for s in STATE.values() if s["y"] and s["c"] >= NEAR_HIGH * s["y"] and not s["whole"] and not FUND.search(s["symbol"]))\n',
         '        waiting = [k for k, s in STATE.items() if s["y"] and s["c"] >= NEAR_HIGH * s["y"] and not s["whole"]]\n'),
        ('        if waiting:\n            notes.append(f"{waiting:,} stocks near a high wait for their 10-year high, which the admin\'s Mac reads in the evening. Until then "\n',
         '        with conn() as c:                                       # ── SCREENER_VPS_20261231 ── (TD-435) funds never get one; a few stocks Kite does not know\n            names = {r["symbol"]: r["name"] for r in c.execute("SELECT symbol,name FROM stocks")}\n        waiting = sum(1 for k in waiting if not is_fund(k, names.get(k)))\n        if waiting > 20:\n            notes.append(f"{waiting:,} stocks near a high wait for their 10-year high, which is read from Kite in the evening. Until then "\n'),
    ],
    'monitor_server/test_screener.py': [
        ('# monitor_server/test_screener.py — ── STOCK_SCREENER_20261231 ── (TD-434) TC-SCREEN-0001…0028, 0035\n',
         '# monitor_server/test_screener.py — ── STOCK_SCREENER_20261231 ── (TD-434) TC-SCREEN-0001…0028, 0035, 0036\n'),
        ('check("TC-SCREEN-0015 the portal asks for the 10-year high of stocks near their 52-week high, never of a fund",\n',
         'check("TC-SCREEN-0015 the portal asks for the 10-year high of a stock, never of a fund",\n'),
        ('      "S00" in X.need_highs(ts("18:00")) and "GOLDBEES" not in X.need_highs(ts("18:00")))\n',
         '      "S00" in X.need_highs(ts("18:00")) and "GOLDBEES" not in X.need_highs(ts("18:00")))\nwas = X.STATE["S05"]["y"]\nX.STATE["S05"]["y"] = was * 2                # half of its high: far away\norder = X.need_highs(ts("18:00"))\nX.STATE["S05"]["y"] = was\ncheck("TC-SCREEN-0036 every stock is asked for, the ones near their high first", order[-1] == "S05" and len(order) == 24, order)\n'),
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
print(f"ok {FENCE} applied: the VPS reads the 10-year highs, of every stock. Commit the changed files and this script; the Fleet Monitor needs its own deploy.")
