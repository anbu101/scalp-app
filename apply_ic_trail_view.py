#!/usr/bin/env python3
# apply_ic_trail_view.py — fence IC_TRAIL_VIEW_20261222 (TD-319, TD-320, DEF-235)
# 22 Dec 2026, asked by Anbu: "The Adj BUY leg in IC4 has Trailing SL but those details are not visually shown in the
# Dashboard or Fleet. Needs this in both places" and "It should update both new High and new SL everytime".
# Items 1-5 are display only: when the trailing starts, what it follows and when it sells are unchanged. Item 6 is a fix (DEF-235, TD-320).
#   1. ic_group_manager.py: trail_view(), a read of an open adjustment buy's trailing SL: the high (best 1-minute close
#      since entry), the level where it starts, and the SL that high gives once started.
#   2. ic_state_routes.py: each leg of /api/ic/<id>/state carries `trail`; the panel reads it every 5 s.
#   3. ICPanel.jsx + new TrailRow.jsx: a line under the adjustment buy with the high, the SL and a bar (admin view only,
#      as the stop levels are).
#   4. snapshot.py: the Fleet report carries `trails` on every tick, so a new high and its SL reach the portal together.
#   5. monitor_server/pages.py + FleetStrategyDetail.jsx: the website and the app's Fleet page show the same under the bar.
#   6. ic_group_manager.py: once trailing, every new high is saved to the session file, so a restart keeps the high and its SL
#      (before, it came back with the high saved when the trailing started: 150 for a real 200, SL 112.50 for 150).
# Goes live: 1-4, 6 and the app's Fleet page with the next app release (each machine needs it to SEND its trail); the website with
# ./monitor_server/deploy-monitor.command. An older app or portal is drawn as before.
# Tests: TC-IC4-0214..0219, TC-MON-0056, TC-MONSRV-0200, TC-FLEETAPP-0053.
# Run: python3 apply_ic_trail_view.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "IC_TRAIL_VIEW_20261222"
PARENTS = {'backend/app/api/ic_state_routes.py': 'IC4_ICEFIELD_20261211',
 'backend/app/api/test_ic_closed_route.py': 'CLOSED_TODAY_LEGS_20261030',
 'backend/app/engine/ic/ic_group_manager.py': 'PICK_RECORD_20261218',
 'backend/app/engine/ic/test_ic4_icefield.py': 'IC4_ED2_20261213',
 'backend/app/monitor/snapshot.py': 'FLEET_STRAT_DETAIL_20261221',
 'backend/app/monitor/test_monitor_ship.py': 'FLEET_STRAT_DETAIL_20261221',
 'frontend/scripts/test_fleet_views.mjs': 'FLEET_STRAT_DETAIL_20261221',
 'frontend/src/pages/FleetStrategyDetail.jsx': 'FLEET_STRAT_DETAIL_20261221',
 'frontend/src/strategies/ic/ICPanel.jsx': 'IC4_ICEFIELD_20261211',
 'monitor_server/pages.py': 'FLEET_STRAT_DETAIL_20261221',
 'monitor_server/test_monitor_server.py': 'FLEET_STRAT_DETAIL_20261221'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_ic_trail_view.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = [["backend/app/engine/ic", "backend/app/monitor", "backend/app/api/test_ic_closed_route.py"], ["monitor_server"],   # groups run side by side
         ["frontend/scripts/test_fleet_page.mjs", "frontend/scripts/test_fleet_views.mjs", "frontend/scripts/test_ic_trail.mjs"]]
EDITS = {'backend/app/api/ic_state_routes.py': [('                        "tp":            leg.tp,\n',
                                         '                        "tp":            leg.tp,\n'
                                         '                        "trail":         gm.trail_view(leg.leg_id) if hasattr(gm, "trail_view") else None,   # ── '
                                         'IC_TRAIL_VIEW_20261222 ──\n')],
 'backend/app/api/test_ic_closed_route.py': [('\nlicense_state.ui_level = _real_level\n',
                                              '\n'
                                              'print("── 10. trailing SL of an adjustment buy (IC_TRAIL_VIEW_20261222, TD-319)")\n'
                                              'import types   # noqa: E402\n'
                                              'import app.engine.ic.ic_runtime as IR   # noqa: E402\n'
                                              '_mk_leg = lambda lid, **k: types.SimpleNamespace(**dict(dict(   # noqa: E731\n'
                                              '    leg_id=lid, action="BUY", opt_type="PE", symbol=lid, qty=130, entry_price=86.75, sl=60.72, tp=None, state="OPEN", '
                                              'exit_price=None,\n'
                                              '    exit_reason=None, mtc_repinned=False, wing_fallback=False, pnl=lambda: None), **k))\n'
                                              '_view = {"armed": True, "high": 160.0, "arm_at": 151.81, "sl": 120.0, "arm_pct": 75.0, "give_pct": 25.0}\n'
                                              '_core = types.SimpleNamespace(legs={k: _mk_leg(k) for k in ("L2", "L2A")}, state="OPEN", mtc_fired=False, '
                                              'double_sl_minute=False)\n'
                                              '_gm = types.SimpleNamespace(_latch_today=lambda: True, current_group=lambda: _core, leg_runtime=lambda lid: {}, '
                                              'is_paper=lambda: False,\n'
                                              '                            trail_view=lambda lid: dict(_view) if lid == "L2A" else None)\n'
                                              '_keep_rt = (IR.get_ic_manager, IR.get_ic_engine)\n'
                                              'IR.get_ic_manager, IR.get_ic_engine = (lambda sid: _gm), (lambda sid: object())\n'
                                              '_g1 = R.get_ic_state("IC_V4")["group"]\n'
                                              '_view.update(high=200.0, sl=150.0)\n'
                                              '_g2 = R.get_ic_state("IC_V4")["group"]\n'
                                              'IR.get_ic_manager, IR.get_ic_engine = _keep_rt\n'
                                              '_by = lambda g: {x["leg_id"]: x["trail"] for x in g["legs"]}   # noqa: E731\n'
                                              'check("TC-IC4-0215 /state gives each leg its trailing SL as the engine has it now (none for a leg without one): a new '
                                              'high "\n'
                                              '      "and the SL it gives are in the next answer", _by(_g1) == {"L2": None, "L2A": dict(_view, high=160.0, sl=120.0)}\n'
                                              '      and _by(_g2) == {"L2": None, "L2A": _view}, str((_g1, _g2)))\n'
                                              '\n'
                                              'license_state.ui_level = _real_level\n')],
 'backend/app/engine/ic/ic_group_manager.py': [('            tr["best"] = max(float(tr.get("best") or entry), close)\n',
                                                '            was = float(tr.get("best") or entry)\n            tr["best"] = max(was, close)\n'),
                                               ('                                f"{tr[\'pct\']:g}% under the best close")\n',
                                                '                                f"{tr[\'pct\']:g}% under the best close")\n'
                                                '                self._persist_session()\n'
                                                '            elif tr.get("armed") and tr["best"] > was:   # ── IC_TRAIL_VIEW_20261222 ── (DEF-235) a restart keeps this '
                                                'high, so the SL never loosens\n'),
                                               ('        return dict(self._rt.get(leg_id) or {})\n\n\n',
                                                '        return dict(self._rt.get(leg_id) or {})\n'
                                                '\n'
                                                '    # ── IC_TRAIL_VIEW_20261222 ── (TD-319) read only: what the Dashboard panel and the Fleet report show of T\n'
                                                '    def trail_view(self, leg_id: str) -> Optional[dict]:\n'
                                                '        """The trailing SL of an open adjustment buy, as _adj_trail_minute_check works it: `high` = the best 1-minute\n'
                                                '        close since entry, `arm_at` = the high at which it starts, `sl` = the level a 1-minute close at or under '
                                                'closes\n'
                                                '        the leg (None until it has started). None when the leg has no trail, is closed, or was carried overnight."""\n'
                                                '        try:\n'
                                                '            leg = self._core.legs.get(leg_id)\n'
                                                '            tr = (self._rt.get(leg_id) or {}).get("trail")\n'
                                                '            if leg is None or not tr or not leg.is_adjust or leg.state != L_OPEN or leg.carried:\n'
                                                '                return None\n'
                                                '            entry = float(leg.entry_price or 0)\n'
                                                '            if entry <= 0:\n'
                                                '                return None\n'
                                                '            arm, pct = float(tr["arm"]), float(tr["pct"])\n'
                                                '            high, armed = max(float(tr.get("best") or entry), entry), bool(tr.get("armed"))\n'
                                                '            return {"armed": armed, "high": round(high, 2), "arm_at": round(entry * (1 + arm / 100.0), 2),\n'
                                                '                    "sl": round(high * (1 - pct / 100.0), 2) if armed else None, "arm_pct": arm, "give_pct": pct}\n'
                                                '        except Exception:\n'
                                                '            return None\n'
                                                '\n')],
 'backend/app/engine/ic/test_ic4_icefield.py': [('#                the trail state survives a persist / restore\n',
                                                 '#                the trail state survives a persist / restore\n'
                                                 '#   ── IC_TRAIL_VIEW_20261222 ── (TD-319)\n'
                                                 '#   TC-IC4-0214  what the Dashboard and the Fleet report read of T: a new high moves the high AND the SL together\n'
                                                 '#   TC-IC4-0219  (DEF-235) a high made after the start survives a restart, so the SL does not loosen\n'),
                                                ('\ndef test_tc_ic4_0014b_no_trail_keys_no_trail(clock):\n',
                                                 '\n'
                                                 '# ── IC_TRAIL_VIEW_20261222 ── (TD-319) the reading the two pages show\n'
                                                 'def test_tc_ic4_0214_trail_view_moves_high_and_sl_together(clock):\n'
                                                 '    cfg = _ic4_cfg()\n'
                                                 '    cfg["adjust"]["L1"].update({"tp_val": 0, "trail_arm": 75, "trail_pct": 25})\n'
                                                 '    m, ex, g = _mgr(cfg, clock)\n'
                                                 '    m.on_tick(11, g.legs["L1"].sl + 1)\n'
                                                 '    ex.ltp["N24100PE"] = 70.0; LTPStore.set("N24100PE", 70.0)\n'
                                                 '    clock[0] += 61\n'
                                                 '    m.process_due(int(clock[0]))                       # L1A bought @ 80: starts at 140\n'
                                                 '    l1a, tok = g.legs["L1A"], m._rt["L1A"]["token"]\n'
                                                 '    view = lambda: (lambda v: (v["armed"], v["high"], v["sl"]))(m.trail_view("L1A"))   # noqa: E731\n'
                                                 '\n'
                                                 '    def minute(ltp):\n'
                                                 '        clock[0] += 30\n'
                                                 '        m.on_tick(tok, ltp)\n'
                                                 '        clock[0] = (int(clock[0]) // 60 + 1) * 60 + 5\n'
                                                 '        m.process_due(int(clock[0]))\n'
                                                 '\n'
                                                 '    assert m.trail_view("L1A") == {"armed": False, "high": 80.0, "arm_at": 140.0, "sl": None, "arm_pct": 75.0, '
                                                 '"give_pct": 25.0}\n'
                                                 '    minute(100.0)\n'
                                                 '    assert view() == (False, 100.0, None)              # a new high before the start: shown, no SL yet\n'
                                                 '    minute(150.0)\n'
                                                 '    assert view() == (True, 150.0, 112.5)\n'
                                                 '    minute(200.0)\n'
                                                 '    assert view() == (True, 200.0, 150.0)              # a new high: both move\n'
                                                 '    minute(180.0)\n'
                                                 '    assert view() == (True, 200.0, 150.0)              # a lower close: neither moves\n'
                                                 '    before = dict(m._rt["L1A"]["trail"])\n'
                                                 '    m.trail_view("L1A")\n'
                                                 '    assert m._rt["L1A"]["trail"] == before             # reading changes nothing\n'
                                                 '    assert m.trail_view("L2") is None and m.trail_view("NOPE") is None   # a leg with no trail\n'
                                                 '    l1a.carried = True\n'
                                                 '    assert m.trail_view("L1A") is None                 # carried: the engine no longer trails it\n'
                                                 '    l1a.carried = False\n'
                                                 '    minute(150.0)                                      # 150 <= 150: closed AT the SL shown\n'
                                                 '    assert l1a.state == L_CLOSED and l1a.exit_reason == "TP" and m.trail_view("L1A") is None\n'
                                                 '\n'
                                                 '\n'
                                                 '# ── IC_TRAIL_VIEW_20261222 ── (DEF-235) a high made after the start is on disk at once\n'
                                                 'def test_tc_ic4_0219_restart_keeps_the_latest_high(clock, monkeypatch):\n'
                                                 '    cfg = _ic4_cfg()\n'
                                                 '    cfg["adjust"]["L1"].update({"tp_val": 0, "trail_arm": 75, "trail_pct": 25})\n'
                                                 '    m, ex, g = _mgr(cfg, clock)\n'
                                                 '    m.on_tick(11, g.legs["L1"].sl + 1)\n'
                                                 '    ex.ltp["N24100PE"] = 70.0; LTPStore.set("N24100PE", 70.0)\n'
                                                 '    clock[0] += 61\n'
                                                 '    m.process_due(int(clock[0]))\n'
                                                 '    tok = m._rt["L1A"]["token"]\n'
                                                 '\n'
                                                 '    def minute(ltp):\n'
                                                 '        clock[0] += 30\n'
                                                 '        m.on_tick(tok, ltp)\n'
                                                 '        clock[0] = (int(clock[0]) // 60 + 1) * 60 + 5\n'
                                                 '        m.process_due(int(clock[0]))\n'
                                                 '\n'
                                                 '    minute(150.0)                                      # started: SL 112.50\n'
                                                 '    minute(200.0)                                      # a new high: SL 150\n'
                                                 '    payload = ic_carry_store.load_session("IC_V2")\n'
                                                 '    if isinstance(payload, tuple):\n'
                                                 '        payload = payload[0]\n'
                                                 '    m2, _ex2 = make_mgr()                              # the app restarts\n'
                                                 '    assert m2.restore_session_payload(payload)\n'
                                                 '    v = m2.trail_view("L1A")\n'
                                                 '    assert (v["armed"], v["high"], v["sl"]) == (True, 200.0, 150.0)\n'
                                                 '    saves = []\n'
                                                 '    monkeypatch.setattr(m, "_persist_session", lambda: saves.append(1))\n'
                                                 '    minute(180.0)                                      # no new high: nothing to save\n'
                                                 '    assert saves == [] and g.legs["L1A"].state == L_OPEN\n'
                                                 '\n'
                                                 '\n'
                                                 'def test_tc_ic4_0014b_no_trail_keys_no_trail(clock):\n')],
 'backend/app/monitor/snapshot.py': [('# Read only, own queries, never raises: a failure leaves the fields out and the legs as they were.\n',
                                      '# Read only, own queries, never raises: a failure leaves the fields out and the legs as they were.\n'
                                      '#\n'
                                      '# ── IC_TRAIL_VIEW_20261222 ── (TD-319) `trails` {leg id: ICGroupManager.trail_view}: the high and the trailing SL of an\n'
                                      '#   open condor adjustment buy. Its own key, like `marks`: it is sent on every tick, so a new high and the SL it gives\n'
                                      '#   reach the portal together without the whole leg list being sent again.\n'),
                                     ('\ndef _target_for(sid: str, now: float):\n',
                                      '\n'
                                      'def _trails(sid: str) -> Dict[str, dict]:\n'
                                      '    """── IC_TRAIL_VIEW_20261222 ── {leg id: trailing SL} of a condor\'s open LIVE adjustment buys, from the engine."""\n'
                                      '    out: Dict[str, dict] = {}\n'
                                      '    if sid not in ("IC_V1", "IC_V2", "IC_V4"):\n'
                                      '        return out\n'
                                      '    try:\n'
                                      '        from app.engine.ic.ic_runtime import get_ic_manager\n'
                                      '        gm = get_ic_manager(sid)\n'
                                      '        core = gm.current_group() if gm is not None and not gm.is_paper() else None\n'
                                      '        for lid in list(core.legs) if core is not None else []:\n'
                                      '            v, rid = gm.trail_view(lid), gm.leg_runtime(lid).get("db_id")\n'
                                      '            if v and rid:\n'
                                      '                out[f"LIVE:{rid}"] = v\n'
                                      '    except Exception:\n'
                                      '        pass\n'
                                      '    return out\n'
                                      '\n'
                                      '\n'
                                      'def _target_for(sid: str, now: float):\n'),
                                     ('        marks: Dict[str, list] = {}   # ── FLEET_STRAT_DETAIL_20261221 ──\n',
                                      '        marks: Dict[str, list] = {}   # ── FLEET_STRAT_DETAIL_20261221 ──\n'
                                      '        trails: Dict[str, dict] = {}   # ── IC_TRAIL_VIEW_20261222 ──\n'),
                                     ('            sid = row["id"]\n',
                                      '            sid = row["id"]\n'
                                      '            if row.get("open_legs"):   # ── IC_TRAIL_VIEW_20261222 ──\n'
                                      '                trails.update(_trails(str(sid)))\n'),
                                     ('                "marks": {x["id"]: marks[x["id"]] for x in legs[:MAX_LEGS] if x.get("id") in marks},   # ── '
                                      'FLEET_STRAT_DETAIL_20261221 ──\n',
                                      '                "marks": {x["id"]: marks[x["id"]] for x in legs[:MAX_LEGS] if x.get("id") in marks},   # ── '
                                      'FLEET_STRAT_DETAIL_20261221 ──\n'
                                      '                "trails": trails,   # ── IC_TRAIL_VIEW_20261222 ──\n')],
 'backend/app/monitor/test_monitor_ship.py': [('      (_t_bank, _t_tgt, _t_max, _t_sl, _t_cut, _snap_broken.get("error")))\n',
                                               '      (_t_bank, _t_tgt, _t_max, _t_sl, _t_cut, _snap_broken.get("error")))\n'
                                               "# ── IC_TRAIL_VIEW_20261222 ── (TD-319) the trailing SL of a condor's adjustment buy travels on every tick\n"
                                               'import app.engine.ic.ic_runtime as IR   # noqa: E402\n'
                                               '_keep_ic = IR.get_ic_manager\n'
                                               '_tv = {"armed": True, "high": 160.0, "arm_at": 151.81, "sl": 120.0, "arm_pct": 75.0, "give_pct": 25.0}\n'
                                               'class _ICMgr:\n'
                                               '    paper = False\n'
                                               '    def current_group(self): return type("G", (), {"legs": {"L1": 1, "L1A": 1, "L2A": 1}})()\n'
                                               '    def is_paper(self): return self.paper\n'
                                               '    def trail_view(self, lid): return dict(_tv) if lid in ("L1A", "L2A") else None\n'
                                               '    def leg_runtime(self, lid): return {"db_id": {"L1": "t1", "L1A": "t2"}.get(lid)}   # L2A: no trade row yet\n'
                                               '_icm = _ICMgr()\n'
                                               'IR.get_ic_manager = lambda sid: _icm if sid == "IC_V4" else None\n'
                                               '_tr1 = snapshot.build()\n'
                                               '_tv.update(high=200.0, sl=150.0)\n'
                                               '_tr2 = snapshot.build()\n'
                                               '_icm.paper = True\n'
                                               '_tr3 = snapshot.build()\n'
                                               'IR.get_ic_manager = lambda sid: (_ for _ in ()).throw(RuntimeError("no manager"))\n'
                                               '_tr4 = snapshot.build()\n'
                                               'IR.get_ic_manager = _keep_ic\n'
                                               'check("TC-MON-0056 the snapshot carries `trails`, the high and the trailing SL of a condor\'s open LIVE adjustment buy '
                                               'by leg id; "\n'
                                               '      "a new high and its SL go out together in the next report while the leg list\'s fingerprint stays the same (the '
                                               'list "\n'
                                               '      "is not sent again); a leg with no trail or no trade row, and a paper group, send none; an engine that cannot be '
                                               '"\n'
                                               '      "read gives none and the snapshot is still built",\n'
                                               '      _tr1["trails"] == {"LIVE:t2": dict(_tv, high=160.0, sl=120.0)} and _tr2["trails"] == {"LIVE:t2": _tv}\n'
                                               '      and shipper._legs_hash(_tr1["legs"]) == shipper._legs_hash(_tr2["legs"]) and _tr3["trails"] == {}\n'
                                               '      and _tr4["trails"] == {} and len(_tr4["legs"]) == 7, (_tr1.get("trails"), _tr2.get("trails"), _tr3.get("trails"), '
                                               '_tr4.get("error")))\n'),
                                              ('print(f"\\n{\'FAILED: \' + \', \'.join(FAILS) if FAILS else \'ALL PASSED\'}  ({40 - len(FAILS)}/40)")   # ── '
                                               'FLEET_STRAT_DETAIL_20261221 ── +3\n',
                                               'print(f"\\n{\'FAILED: \' + \', \'.join(FAILS) if FAILS else \'ALL PASSED\'}  ({41 - len(FAILS)}/41)")   # ── '
                                               'FLEET_STRAT_DETAIL_20261221 ── +3\n')],
 'frontend/scripts/test_fleet_views.mjs': [('\nconsole.log(`\\n${pass} passed, ${fail} failed`);\n',
                                            '\n'
                                            '// ── IC_TRAIL_VIEW_20261222 ── (TD-319) the trailing SL of an adjustment buy ──────────\n'
                                            'await tc("TC-FLEETAPP-0053", "An Icefield adjustment buy shows its trailing SL under the bar, on a desktop and on a phone: '
                                            'where it starts and the "\n'
                                            '  + "high so far, then the SL and the high once it is on; the 5-second refresh moves both to a new high; the sold leg shows '
                                            'none, and neither "\n'
                                            '  + "does a leg from a portal that sends no trail", async () => {\n'
                                            '  localStorage.clear();\n'
                                            '  const leg = (id, side, o) => ({ id, side, name: side === "BUY" ? "NIFTY 25550 PE" : "NIFTY 25500 CE", expiry: "22 Dec", '
                                            'qty: 130, entry: 86.75,\n'
                                            '    entry_ts: NOW - 3600, entry_day: "", ltp: 143.25, stale: false, sl: 60.72, tp: null, pnl: 7345,\n'
                                            '    bar: { pos: 0.1, mark: null, left: "trail", right: "stop", text: "8.56 pts to trailing start" }, ...o });\n'
                                            '  const mk = (trail) => {\n'
                                            '    const d = { key: "K-1", id: "IC_V4", name: "Icefield", mtm: 100, realised: 0, unrealised: 100, prices: true, asof: NOW '
                                            '- 2, whole: null, note: "",\n'
                                            '      open: [leg("s", "SELL", {}), leg("b", "BUY", { trail })], closed: [] };\n'
                                            '    const data = heroData({ mtm: 100, realised: 0, unrealised: 100, booked: 0 }, [{ ...heroMachine("K-1", "Ravi", [[600, '
                                            '100]], 100), booked: 0,\n'
                                            '      strategies: [{ name: "Icefield", id: "IC_V4", mtm: 100, in_trade: true, closed_trades: 0, open_legs: 2, detail: d }] '
                                            '}], fleetLine);\n'
                                            '    data.data.strategies = [{ name: "Icefield", machines: 1, mtm: 100 }];\n'
                                            '    return data;\n'
                                            '  };\n'
                                            '  const wait = { armed: false, high: 143.25, arm_at: 151.81, sl: null, arm_pct: 75, give_pct: 25 };\n'
                                            '  const notes = (el) => [...el.querySelectorAll(\'[data-testid="fleet-x-trail"]\')].map((x) => '
                                            '`${x.getAttribute("data-armed")} ${norm(x.textContent)}`).join("|");\n'
                                            '  for (const [w, box] of [[1280, \'[data-testid="fleet-matrix"]\'], [390, \'[data-testid="fleet-machine"]\']]) {\n'
                                            '    localStorage.clear();\n'
                                            '    ROUTES = { data: mk(wait), [IDX]: idxAnswer };\n'
                                            '    const p = w === 390 ? fresh("/fleet", 390) : fresh("/fleet");\n'
                                            '    await until(() => p.el.querySelector(`${box} [data-testid="fleet-x-box"]`), "the box");\n'
                                            '    if (!p.el.querySelector(\'[data-testid="fleet-x-panel"]\')) click(p.el.querySelector(`${box} '
                                            '[data-testid="fleet-x-box"]`));\n'
                                            '    await until(() => p.el.querySelector(\'[data-testid="fleet-x-panel"]\'), "the panel");\n'
                                            '    ok(notes(p.el) === "0 Trailing SL starts at 151.81 (+75%) · high 143.25", `${w}: before it starts: ${notes(p.el)}`);\n'
                                            '    ROUTES = { data: mk({ ...wait, armed: true, high: 160, sl: 120 }), [IDX]: idxAnswer };\n'
                                            '    await until(() => notes(p.el) === "1 Trailing SL 120.00 · high 160.00", `${w}: on: ${notes(p.el)}`, 9000);\n'
                                            '    ROUTES = { data: mk({ ...wait, armed: true, high: 200, sl: 150 }), [IDX]: idxAnswer };\n'
                                            '    await until(() => notes(p.el) === "1 Trailing SL 150.00 · high 200.00", `${w}: a new high: ${notes(p.el)}`, 9000);\n'
                                            '    ROUTES = { data: mk(undefined), [IDX]: idxAnswer };\n'
                                            '    await until(() => notes(p.el) === "", `${w}: no trail sent: ${notes(p.el)}`, 9000);\n'
                                            '    click(p.el.querySelector(\'[data-testid="fleet-x-close"]\'));\n'
                                            '    await until(() => !p.el.querySelector(\'[data-testid="fleet-x-panel"]\'), "Close");\n'
                                            '    p.unmount();\n'
                                            '  }\n'
                                            '});\n'
                                            '\n'
                                            'console.log(`\\n${pass} passed, ${fail} failed`);\n')],
 'frontend/src/pages/FleetStrategyDetail.jsx': [('}\nconst barNote = (b) => `${b.left === "entry" ? "from entry · " : ""}${b.text}`;\n',
                                                 '}\n'
                                                 "/* ── IC_TRAIL_VIEW_20261222 ── (TD-319) a bought leg's trailing SL (the portal's `trail`): the high and the SL it "
                                                 'gives, or where it starts */\n'
                                                 'function TrailNote({ t }) {\n'
                                                 '  const b = (v) => <b style={{ color: t.armed ? colors.success : colors.text.primary, fontVariantNumeric: '
                                                 '"tabular-nums" }}>{px(v)}</b>;\n'
                                                 '  return (\n'
                                                 '    <div data-testid="fleet-x-trail" data-armed={t.armed ? "1" : "0"} style={{ ...dim, marginTop: 2 }}>\n'
                                                 '      {t.armed ? <>Trailing SL {b(t.sl)} · high {b(t.high)}</>\n'
                                                 '        : <>Trailing SL starts at {b(t.arm_at)}{t.arm_pct !== null && t.arm_pct !== undefined && ` (+${t.arm_pct}%)`} '
                                                 '· high {b(t.high)}</>}\n'
                                                 '    </div>\n'
                                                 '  );\n'
                                                 '}\n'
                                                 'const barNote = (b) => `${b.left === "entry" ? "from entry · " : ""}${b.text}`;\n'),
                                                ('  const bars = open.some((v) => v.bar);\n', '  const bars = open.some((v) => v.bar || v.trail);\n'),
                                                ('                  {v.bar && <><DistanceBar pos={v.bar.pos} mark={v.bar.mark} /><span '
                                                 'style={dim}>{barNote(v.bar)}</span></>}</td>}\n',
                                                 '                  {v.bar && <><DistanceBar pos={v.bar.pos} mark={v.bar.mark} /><span '
                                                 'style={dim}>{barNote(v.bar)}</span></>}\n'
                                                 '                  {v.trail && <TrailNote t={v.trail} />}</td>}\n'),
                                                ('              {v.bar && <><DistanceBar pos={v.bar.pos} mark={v.bar.mark} /><div '
                                                 'style={dim}>{barNote(v.bar)}</div></>}\n',
                                                 '              {v.bar && <><DistanceBar pos={v.bar.pos} mark={v.bar.mark} /><div '
                                                 'style={dim}>{barNote(v.bar)}</div></>}\n'
                                                 '              {v.trail && <TrailNote t={v.trail} />}\n')],
 'frontend/src/strategies/ic/ICPanel.jsx': [('import { useEffect, useRef, useState } from "react";\n',
                                             'import { Fragment, useEffect, useRef, useState } from "react";\n'),
                                            ('import BrokerChip from "../../components/BrokerChip"; // ACC2_W3\n',
                                             'import BrokerChip from "../../components/BrokerChip"; // ACC2_W3\n'
                                             'import TrailRow from "./TrailRow.jsx";   // ── IC_TRAIL_VIEW_20261222 ──\n'),
                                            ('                  <tr key={l.leg_id} style={{\n',
                                             '                  <Fragment key={l.leg_id}>\n                  <tr style={{\n'),
                                            ('                  </tr>\n',
                                             '                  </tr>\n'
                                             '                  {showParams && <TrailRow leg={l} colSpan={10} />}   {/* ── IC_TRAIL_VIEW_20261222 ── (UI_MASK: levels '
                                             'are admin-only) */}\n'
                                             '                  </Fragment>\n')],
 'monitor_server/pages.py': [('.xd .xt th.w,.xd .xt td.w{width:30%;padding-left:18px;text-align:left}.xd .xt td.w small{display:block;margin:2px 0 0}\n',
                              '.xd .xt th.w,.xd .xt td.w{width:30%;padding-left:18px;text-align:left}.xd .xt td.w small{display:block;margin:2px 0 0}\n'
                              '.xd .xt td.w small.tr{white-space:normal}.xd .xt td.w small.tr b{color:var(--fg);font-weight:650}.xd .xt td.w small.tr.on '
                              'b{color:var(--up)}\n'),
                             ('\ndef _whole_bar(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:\n',
                              '\n'
                              'def _trail(tr: Any, entry: Optional[float], ltp: Optional[float], sl: Optional[float]) -> Optional[Dict[str, Any]]:\n'
                              '    """── IC_TRAIL_VIEW_20261222 ── (TD-319) a bought leg\'s trailing SL as its machine sent it (snapshot.py `trails`), and its\n'
                              '    bar. Not started: from the level where it starts (left) to the stop (right), the entry marked. Started: from the\n'
                              '    high (left) to the trailing SL (right). None when the report has none for this leg (another leg, an older app)."""\n'
                              '    if not isinstance(tr, dict):\n'
                              '        return None\n'
                              '    high, at, tsl = _fnum(tr.get("high")), _fnum(tr.get("arm_at")), _fnum(tr.get("sl"))\n'
                              '    armed = bool(tr.get("armed")) and tsl is not None\n'
                              '    if high is None or at is None:\n'
                              '        return None\n'
                              '    out: Dict[str, Any] = {"armed": armed, "high": high, "arm_at": at, "sl": tsl if armed else None,\n'
                              '                           "arm_pct": _fnum(tr.get("arm_pct")), "give_pct": _fnum(tr.get("give_pct")), "bar": None}\n'
                              '    left, right = (high, tsl) if armed else (at, sl if sl is not None else entry)\n'
                              '    if ltp is None or right is None or left <= right:\n'
                              '        return out\n'
                              '    pos = (left - ltp) / (left - right)\n'
                              '    if armed:\n'
                              '        text = "at or past the trailing SL" if pos >= 1 else f"{_pts(ltp - tsl)} pts to trailing SL"\n'
                              '    else:\n'
                              '        text = ("at or past the stop" if pos >= 1 and sl is not None else\n'
                              '                "starts if this minute closes here" if pos <= 0 else f"{_pts(at - ltp)} pts to trailing start")\n'
                              '        if sl is not None and pos < 1:\n'
                              '            text += f" · {_pts(ltp - sl)} pts to stop"\n'
                              '    out["bar"] = {"pos": _clamp01(pos), "mark": _clamp01((left - entry) / (left - right)) if entry is not None and not armed else None,\n'
                              '                  "left": "high" if armed else "trail", "right": "stop", "text": text}\n'
                              '    return out\n'
                              '\n'
                              '\n'
                              'def _trail_note(t: Dict[str, Any]) -> str:\n'
                              '    """── IC_TRAIL_VIEW_20261222 ── the line under the bar: the high and the SL it gives, or where the trailing starts."""\n'
                              '    if t["armed"]:\n'
                              '        return f\'Trailing SL <b>{_px(t["sl"])}</b> · high <b>{_px(t["high"])}</b>\'\n'
                              '    pct = f\' (+{t["arm_pct"]:g}%)\' if t["arm_pct"] is not None else ""\n'
                              '    return f\'Trailing SL starts at <b>{_px(t["arm_at"])}</b>{pct} · high <b>{_px(t["high"])}</b>\'\n'
                              '\n'
                              '\n'
                              'def _whole_bar(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:\n'),
                             ('    marks = data.get("marks") if isinstance(data.get("marks"), dict) else None\n',
                              '    marks = data.get("marks") if isinstance(data.get("marks"), dict) else None\n'
                              '    trails = data.get("trails") if isinstance(data.get("trails"), dict) else {}   # ── IC_TRAIL_VIEW_20261222 ──\n'),
                             ('            sl, tp = _fnum(lg.get("sl")), _fnum(lg.get("tp"))\n',
                              '            sl, tp = _fnum(lg.get("sl")), _fnum(lg.get("tp"))\n'
                              '            t = _trail(trails.get(v["id"]), entry, ltp, sl)   # ── IC_TRAIL_VIEW_20261222 ── its bar stands in for the plain one\n'
                              '            tbar = t.pop("bar") if t else None\n'),
                             ('                     bar=_leg_bar(entry, ltp, sl, tp))\n', '                     bar=tbar or _leg_bar(entry, ltp, sl, tp), trail=t)\n'),
                             ('        bars = any(v["bar"] for v in d["open"])\n',
                              '        bars = any(v["bar"] or v["trail"] for v in d["open"])   # ── IC_TRAIL_VIEW_20261222 ── or a trailing SL to name\n'),
                             ('                bar = (f\'<td class="w">{_bar_svg(b["pos"], b["mark"])}<small>\'\n'
                              '                       f\'{"from entry · " if b["left"] == "entry" else ""}{e(b["text"])}</small></td>\' if b else \'<td '
                              'class="w"></td>\')\n',
                              '                bar = (f\'{_bar_svg(b["pos"], b["mark"])}<small>\'\n'
                              '                       f\'{"from entry · " if b["left"] == "entry" else ""}{e(b["text"])}</small>\' if b else "")\n'
                              '                if v["trail"]:   # ── IC_TRAIL_VIEW_20261222 ──\n'
                              '                    bar += f\'<small class="tr{" on" if v["trail"]["armed"] else ""}">{_trail_note(v["trail"])}</small>\'\n'
                              '                bar = f\'<td class="w">{bar}</td>\'\n')],
 'monitor_server/test_monitor_server.py': [('      pages.APP_JS[-700:])\n',
                                            '      pages.APP_JS[-700:])\n'
                                            '# ── IC_TRAIL_VIEW_20261222 ── (TD-319) the trailing SL of an Icefield adjustment buy: the high and the SL it gives\n'
                                            '_tl = [_xl(31, "IC_V4", "NIFTY26D2225550PE", False, 130, 86.75, _xt(9, 20), sl=60.72), _xl(32, "IC_V4", '
                                            '"NIFTY26D2225500CE", True, 130, 85.5, _xt(9, 18), sl=121.41)]\n'
                                            '_tw = {"armed": False, "high": 143.25, "arm_at": 151.81, "sl": None, "arm_pct": 75.0, "give_pct": 25.0}\n'
                                            '_ton = dict(_tw, armed=True, high=160.0, sl=120.0)\n'
                                            'def _td(ltp, tr, app="12.0.111"):   # noqa: E302\n'
                                            '    return pages.strategy_detail("K-2", _ysn(marks={"LIVE:31": [ltp, 0], "LIVE:32": [12.85, 0]}, **({"trails": {"LIVE:31": '
                                            'tr}} if tr is not None else {})),\n'
                                            '                                 x_rows[1], _tl, app)\n'
                                            '_tleg = lambda d: next(v for v in d["open"] if v["side"] == "BUY")   # noqa: E731\n'
                                            '_t1, _t2, _t3 = _td(143.25, _tw), _td(150.0, _ton), _td(190.0, dict(_ton, high=200.0, sl=150.0))\n'
                                            '_t0 = _td(143.25, None, "12.0.110")\n'
                                            '_th1, _th2, _th3, _th0 = (pages._detail_html(d, "/") for d in (_t1, _t2, _t3, _t0))\n'
                                            'check("TC-MONSRV-0200 an Icefield adjustment buy shows its trailing SL under the bar: before it starts, the level where it '
                                            '"\n'
                                            '      "starts and the high so far, the bar running from that level to the stop with the entry marked; once started, "\n'
                                            '      "the SL and the high, the bar running from the high to the SL; a new high moves both; the sold leg and a "\n'
                                            '      "machine on an app that sends no trail are drawn as before; a malformed trail is left out",\n'
                                            '      _tleg(_t1)["trail"] == dict(_tw) and _tleg(_t1)["bar"] == {"pos": 0.094, "mark": 0.7142, "left": "trail", "right": '
                                            '"stop",\n'
                                            '                                                                   "text": "8.56 pts to trailing start · 82.53 pts to '
                                            'stop"}\n'
                                            '      and "Trailing SL starts at <b>151.81</b> (+75%) · high <b>143.25</b>" in _th1 and \'<small class="tr">\' in _th1\n'
                                            '      and _tleg(_t2)["bar"] == {"pos": 0.25, "mark": None, "left": "high", "right": "stop", "text": "30.00 pts to trailing '
                                            'SL"}\n'
                                            '      and \'<small class="tr on">Trailing SL <b>120.00</b> · high <b>160.00</b></small>\' in _th2\n'
                                            '      and "Trailing SL <b>150.00</b> · high <b>200.00</b>" in _th3 and \'<td data-l="Stop">60.72</td>\' in _th3\n'
                                            '      and _tleg(_td(155.0, _tw))["bar"]["text"] == "starts if this minute closes here · 94.28 pts to stop"\n'
                                            '      and _tleg(_td(119.0, _ton))["bar"]["text"] == "at or past the trailing SL"\n'
                                            '      and _tleg(_td(None, _ton))["bar"] is None and "Trailing SL <b>120.00</b>" in pages._detail_html(_td(None, _ton), '
                                            '"/")\n'
                                            '      and _tleg(_t0)["trail"] is None and _tleg(_t0)["bar"] == pages._leg_bar(86.75, 143.25, 60.72, None) and "Trailing" '
                                            'not in _th0\n'
                                            '      and [v["trail"] for v in _t2["open"] if v["side"] == "SELL"] == [None] and _th2.count("Trailing SL") == 1\n'
                                            '      and _tleg(_td(143.25, "x"))["trail"] is None and _tleg(_td(143.25, {"armed": True, "high": "?"}))["trail"] is None,\n'
                                            '      (_tleg(_t1), _tleg(_t2), _tleg(_t3), _tleg(_t0)))\n')]}
NEW = {'frontend/scripts/test_ic_trail.mjs': '// frontend/scripts/test_ic_trail.mjs — ── IC_TRAIL_VIEW_20261222 ── (TD-319) TC-IC4-0216…0218\n'
                                       "// The Dashboard's condor panel (the REAL strategies/ic/ICPanel.jsx, bundled with esbuild, in jsdom) against a fake app\n"
                                       '// backend: the trailing SL line under an adjustment buy, and that a refresh moves the high and the SL together.\n'
                                       '//   node frontend/scripts/test_ic_trail.mjs        Needs frontend/node_modules (react, react-dom, jsdom, esbuild).\n'
                                       'import { createRequire } from "module";\n'
                                       'import path from "path";\n'
                                       'import { fileURLToPath } from "url";\n'
                                       '\n'
                                       'const here = path.dirname(fileURLToPath(import.meta.url));\n'
                                       'const SRC = path.join(here, "..", "src");\n'
                                       'const require = createRequire(path.join(here, "..", "package.json"));\n'
                                       'const { JSDOM } = require("jsdom");\n'
                                       'const esbuild = require("esbuild");\n'
                                       'let pass = 0, fail = 0;\n'
                                       'const ok = (c, m) => { if (!c) throw new Error(m); };\n'
                                       'async function tc(id, name, fn) {\n'
                                       '  try { await fn(); pass++; console.log(`  ✓ ${id} ${name}`); }\n'
                                       '  catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); }\n'
                                       '}\n'
                                       'const built = await esbuild.build({\n'
                                       '  stdin: { contents: `import { createRoot } from "react-dom/client";\n'
                                       'import ICPanel from "./strategies/ic/ICPanel.jsx";\n'
                                       'export function mount(el) { const r = createRoot(el); r.render(<ICPanel strategyId="IC_V4" />); return () => r.unmount(); }`,\n'
                                       '    resolveDir: SRC, loader: "jsx" },\n'
                                       '  bundle: true, write: false, format: "iife", globalName: "T", jsx: "automatic", loader: { ".js": "jsx", ".css": "empty" },\n'
                                       '  define: { "process.env.NODE_ENV": \'"development"\', "process.env": "{}" }, logLevel: "silent",\n'
                                       '});\n'
                                       'const dom = new JSDOM("<!doctype html><body></body>", { url: "http://localhost/", runScripts: "outside-only", pretendToBeVisual: '
                                       'true });\n'
                                       'const { window } = dom;\n'
                                       'const leg = (o) => ({ leg_id: "L1", action: "SELL", opt_type: "CE", symbol: "S", qty: 130, entry_price: 85.5, sl: 121.41, tp: '
                                       'null, state: "OPEN",\n'
                                       '  exit_price: null, exit_reason: null, is_adjust: false, adjust_of: null, gtt_ids: [], pnl: null, ltp: 12.85, ltp_age_s: 1, '
                                       'open_pnl: 9444, trail: null, ...o });\n'
                                       'let legs = [], admin = true;\n'
                                       'const adj = (o) => leg({ leg_id: "L2A", action: "BUY", opt_type: "PE", symbol: "B", entry_price: 86.75, sl: 60.72, is_adjust: '
                                       'true, adjust_of: "L2",\n'
                                       '  ltp: 143.25, open_pnl: 7345, ...o });\n'
                                       'window.fetch = async (u) => {\n'
                                       '  const url = String(u);\n'
                                       '  const body = /\\/api\\/ic\\/IC_V4\\/state/.test(url) ? { mode: "LIVE", engine_up: true, entry_time: "09:18", exit_time: '
                                       '"15:28", exit_mode: "NEXT_OPEN",\n'
                                       '    group: { state: "OPEN", paper: false, legs, realized_pnl: 0, unrealized_pnl: 1, mtm: 1, open_legs_priced: 2, '
                                       'open_legs_total: 2 } }\n'
                                       '    : url.includes("/system/license") ? { status: "VALID", ui_level: admin ? "admin" : "standard" } : {};\n'
                                       '  return { ok: true, status: 200, json: async () => body, text: async () => JSON.stringify(body), headers: { get: () => '
                                       '"application/json" } };\n'
                                       '};\n'
                                       'window.eval(built.outputFiles[0].text + ";window.T=T;");\n'
                                       'const norm = (s) => String(s).replace(/\\s+/g, " ").trim();\n'
                                       'const until = async (f, m, ms = 8000) => { const t = Date.now(); while (!f()) { if (Date.now() - t > ms) throw new Error(`timed '
                                       'out: ${typeof m === "function" ? m() : m}`); await new Promise((r) => setTimeout(r, 25)); } };\n'
                                       'const open = () => { const el = window.document.createElement("div"); window.document.body.append(el); return { el, close: '
                                       'window.T.mount(el) }; };\n'
                                       'const T0 = { armed: false, high: 143.25, arm_at: 151.81, sl: null, arm_pct: 75, give_pct: 25 };\n'
                                       '\n'
                                       'await tc("TC-IC4-0216", "The Dashboard\'s Icefield panel shows a trailing SL line right under the adjustment buy, and under no '
                                       'other leg: before it starts, "\n'
                                       '  + "the high so far, the level where it starts and the points to go; a leg with no trail, or a closed one, has no line", async '
                                       '() => {\n'
                                       '  legs = [leg({}), adj({ trail: T0 }), adj({ leg_id: "L1A", state: "CLOSED", trail: T0 }), leg({ leg_id: "L3", action: "BUY", '
                                       'sl: null })];\n'
                                       '  const p = open();\n'
                                       '  await until(() => p.el.querySelector(\'[data-testid="ic-trail"]\'), "the line");\n'
                                       '  const rows = [...p.el.querySelectorAll(\'[data-testid="ic-trail"]\')], t = norm(rows[0].textContent);\n'
                                       '  ok(rows.length === 1 && rows[0].previousElementSibling.textContent.startsWith("L2·ADJ"), `rows ${rows.length}`);\n'
                                       '  ok(rows[0].children[0].getAttribute("colspan") === String(p.el.querySelectorAll("thead th").length), "the line does not span '
                                       'the table");\n'
                                       '  ok(t.includes("Trailing SL not started") && t.includes("High 143.25") && t.includes("Starts at 151.81") && t.includes("8.56 '
                                       'pts to go")\n'
                                       '    && t.includes("starts at +75%, then follows 25% under the high"), t);\n'
                                       '  ok(Math.abs(Number(rows[0].querySelector(\'[data-testid="ic-trail-bar"]\').dataset.pos) - (143.25 - 60.72) / (151.81 - 60.72)) '
                                       '< 1e-9, "bar");\n'
                                       '  p.close();\n'
                                       '});\n'
                                       'await tc("TC-IC4-0217", "Once it is on, the line shows the high and the SL that high gives; the next 5-second refresh after a '
                                       'new high moves both", async () => {\n'
                                       '  legs = [adj({ ltp: 150, trail: { ...T0, armed: true, high: 160, sl: 120 } })];\n'
                                       '  const p = open(), t = () => norm(p.el.querySelector(\'[data-testid="ic-trail"]\')?.textContent || "");\n'
                                       '  await until(() => t().includes("Trailing SL on"), t);\n'
                                       '  ok(t().includes("High 160.00") && t().includes("SL 120.00") && t().includes("30.00 pts above SL"), t());\n'
                                       '  legs = [adj({ ltp: 195, trail: { ...T0, armed: true, high: 200, sl: 150 } })];\n'
                                       '  await until(() => t().includes("High 200.00") && t().includes("SL 150.00") && t().includes("45.00 pts above SL"), t);\n'
                                       '  p.close();\n'
                                       '});\n'
                                       'await tc("TC-IC4-0218", "A standard user\'s panel has no trailing SL line (stop levels are admin-only there), and an app backend '
                                       'that sends no trail "\n'
                                       '  + "draws the panel as before", async () => {\n'
                                       '  legs = [leg({}), adj({ trail: { ...T0, armed: true, high: 160, sl: 120 } })];\n'
                                       '  admin = false;\n'
                                       '  const p = open();\n'
                                       '  await until(() => p.el.textContent.includes("L2·ADJ") && !p.el.textContent.includes("121.41"), "the standard panel");\n'
                                       '  ok(!p.el.querySelector(\'[data-testid="ic-trail"]\'), "a standard user sees the trailing SL");\n'
                                       '  p.close();\n'
                                       '  admin = true;\n'
                                       '  legs = [leg({}), adj({})];\n'
                                       '  delete legs[1].trail;\n'
                                       '  const q = open();\n'
                                       '  await until(() => q.el.textContent.includes("60.72"), "the panel");\n'
                                       '  ok(!q.el.querySelector(\'[data-testid="ic-trail"]\') && q.el.querySelectorAll("tbody tr").length === 2, "a line with no trail '
                                       'sent");\n'
                                       '  q.close();\n'
                                       '});\n'
                                       'console.log(`\\n${pass} passed, ${fail} failed`);\n'
                                       'process.exit(fail ? 1 : 0);\n',
 'frontend/src/strategies/ic/TrailRow.jsx': '/**\n'
                                            " * ── IC_TRAIL_VIEW_20261222 ── (TD-319) the trailing SL of a condor's adjustment buy, as a line under its leg in ICPanel.\n"
                                            ' * `leg.trail` comes from the engine (ICGroupManager.trail_view) with every 5-second refresh: `high` = the best 1-minute\n'
                                            ' * close since entry, `sl` = the level that high gives (null until the trailing has started), `arm_at` = the high at\n'
                                            ' * which it starts. Nothing is worked out here but the bar: red end = the stop in force, green end = the high (started)\n'
                                            ' * or the level where it starts (not yet), the mark = the latest price.\n'
                                            ' */\n'
                                            'import { colors, alpha } from "../../tokens";\n'
                                            '\n'
                                            'const px = (v) => (v === null || v === undefined ? "—" : Number(v).toFixed(2));\n'
                                            '\n'
                                            'export function trailBar(leg) {\n'
                                            '  const t = leg.trail;\n'
                                            '  if (!t || leg.ltp === null || leg.ltp === undefined) return null;\n'
                                            '  const lo = t.armed ? t.sl : (leg.sl || leg.entry_price), hi = t.armed ? t.high : t.arm_at;\n'
                                            '  if (!(hi > lo)) return null;\n'
                                            '  return Math.max(0, Math.min(1, (leg.ltp - lo) / (hi - lo)));\n'
                                            '}\n'
                                            '\n'
                                            'export default function TrailRow({ leg, colSpan }) {\n'
                                            '  const t = leg.trail;\n'
                                            '  if (!t || leg.state !== "OPEN") return null;\n'
                                            '  const pos = trailBar(leg);\n'
                                            '  const tint = t.armed ? colors.success : colors.text.muted;\n'
                                            '  const fig = (label, v, color) => (\n'
                                            '    <span style={{ whiteSpace: "nowrap" }}>{label} <b style={{ color: color || colors.text.primary, fontFamily: '
                                            '"monospace", fontSize: 12.5 }}>{px(v)}</b></span>);\n'
                                            '  const gap = leg.ltp === null || leg.ltp === undefined ? null : t.armed ? leg.ltp - t.sl : t.arm_at - leg.ltp;\n'
                                            '  return (\n'
                                            '    <tr data-testid="ic-trail" data-armed={t.armed ? "1" : "0"}>\n'
                                            '      <td colSpan={colSpan} style={{ padding: "0 8px 7px" }}>\n'
                                            '        <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "4px 14px", padding: "6px 10px", '
                                            'borderRadius: 6,\n'
                                            '          fontSize: 11.5, color: colors.text.secondary, background: alpha(tint, 8), border: `1px solid ${alpha(tint, 28)}` '
                                            '}}>\n'
                                            '          <b style={{ color: t.armed ? colors.success : colors.text.secondary }}>{t.armed ? "Trailing SL on" : "Trailing SL '
                                            'not started"}</b>\n'
                                            '          {fig("High", t.high)}\n'
                                            '          {t.armed ? fig("SL", t.sl, colors.success) : fig("Starts at", t.arm_at)}\n'
                                            '          {pos !== null && (\n'
                                            '            <div data-testid="ic-trail-bar" data-pos={pos} style={{ position: "relative", flex: "1 1 120px", minWidth: 100, '
                                            'maxWidth: 260, height: 6, borderRadius: 3,\n'
                                            '              background: `linear-gradient(90deg, ${alpha(colors.danger, 60)} 0 35%, ${alpha(colors.text.muted, 30)} 35% '
                                            '65%, ${alpha(colors.success, 55)} 65% 100%)` }}>\n'
                                            '              <i style={{ position: "absolute", top: -4, left: `calc(${pos * 100}% - 1.5px)`, width: 3, height: 14, '
                                            'borderRadius: 2, background: colors.text.primary }} />\n'
                                            '            </div>\n'
                                            '          )}\n'
                                            '          {gap !== null && (\n'
                                            '            <span>{t.armed ? (gap > 0 ? `${px(gap)} pts above SL` : "at or past the SL") : (gap > 0 ? `${px(gap)} pts to '
                                            'go` : "starts if this minute closes here")}</span>)}\n'
                                            '          <span style={{ color: colors.text.muted }}>\n'
                                            '            {t.armed ? `sells when a 1-minute close is at or under the SL (${t.give_pct}% under the high)`\n'
                                            '              : `starts at +${t.arm_pct}%, then follows ${t.give_pct}% under the high`}\n'
                                            '          </span>\n'
                                            '        </div>\n'
                                            '      </td>\n'
                                            '    </tr>\n'
                                            '  );\n'
                                            '}\n'}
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
    homes = [tempfile.mkdtemp(prefix="ic_trail_view_") for _ in TESTS]
    runs = []
    def sweep():
        for r, _ in runs:
            if r.poll() is None: r.terminate(); r.wait()
        for h in homes: shutil.rmtree(h, ignore_errors=True)
    try:
        for h, t in zip(homes, TESTS):
            log = open(os.path.join(h, "suites.log"), "w+", encoding="utf-8")
            runs.append((subprocess.Popen([sys.executable, rs] + t, cwd=repo, env=dict(os.environ, HOME=h, TMPDIR=h), stdout=log, stderr=subprocess.STDOUT), log))
        bad = ""
        for r, log in runs:
            r.wait(); log.seek(0); out = log.read(); log.close()
            print("  " + (out.strip().splitlines() or ["no output"])[-1])
            if r.returncode or "No such file" in out: bad += out[-3000:]
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        sweep(); undo(); die("interrupted during the tests - restored")
    sweep()
    if bad:
        print(bad); undo(); die("suites failed - restored")
print(f"ok {FENCE} applied. Commit the files listed above and this script. The app part ships with the next release; "
      "the website part goes live with ./monitor_server/deploy-monitor.command.")
