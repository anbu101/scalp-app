#!/usr/bin/env python3
# apply_trust_edition.py — fence TRUST_EDITION_20261218 (parents: TRUST_TSG2_20261218, TRUST_WIDEN_20261217)
# 18 Dec 2026 (TD-282, the Edition replay; backtest-trust design TD-273). Apply after apply_trust_tsg2.py is committed.
#   * The evening job and a kit import replay each bridged strategy a second time over the same window at the
#     app's CURRENT default settings (the shipped Edition, config/strategy_loader.DEFAULT_STRATEGY_CONFIGS), at
#     one lot, and store per view: the backtest as the sessions ran, the backtest at the Edition, the difference
#     per LIVE session. A leg counts on the session it was entered; legs still open at the window's end stay out.
#     When every session already ran at the Edition's settings nothing is replayed again.
#   * Analytics → Trust: a table "Backtest at today's Edition settings".
# It uses no slippage figure. Not here: the Bible line (waits for the VPS readings to pass their gates).
# Tests: backend/app/trust/test_trust_edition.py TC-TRUST-0112..0115.
# Run: python3 apply_trust_edition.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "TRUST_EDITION_20261218"
PARENTS = {"backend/app/trust/trust_job.py": "TRUST_WIDEN_20261217",
           "backend/app/trust/trust_live.py": "TRUST_TSG2_20261218",
           "frontend/src/components/analytics/TrustPanel.jsx": "TRUST_TSG2_20261218"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_trust_edition.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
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
 "backend/app/trust/test_trust_view.py": [
  [
   "      and asked == [(\"TMA_V2\", {DAY: {\"tp\": 5}})], (r, asked))",
   "      and asked[0] == (\"TMA_V2\", {DAY: {\"tp\": 5}}), (r, asked))   # the first call; the Edition replay follows"
  ]
 ],
 "backend/app/trust/trust_job.py": [
  [
   "            cfg_by_sid: Optional[Dict[str, Dict[str, dict]]] = None, overrides=None) -> dict:\n",
   "            cfg_by_sid: Optional[Dict[str, Dict[str, dict]]] = None, overrides=None,\n            edition: Optional[Callable] = None) -> dict:\n"
  ],
  [
   "    bt, replays = {}, {}\n",
   "    bt, replays = {}, {}\n    used_cfg: Dict[str, Dict[str, dict]] = {}              # ── TRUST_EDITION_20261218 ── the settings each replay ran with\n"
  ],
  [
   "        bt[sid] = TR.to_core_legs(res)\n",
   "        bt[sid] = TR.to_core_legs(res)\n        used_cfg[sid] = by_day\n"
  ],
  [
   "    s[\"unexplained_max\"] = round(worst, 2)\n",
   "    s[\"unexplained_max\"] = round(worst, 2)\n    # ── TRUST_EDITION_20261218 ── the same sessions replayed at the app's current default settings (the shipped Edition)\n    s[\"edition\"] = {}\n    kills = {tuple(x.split(\" \", 1)) for x in s.get(\"kill_days\") or []}\n    for sid in sorted(bt):\n        try:\n            s[\"edition\"][sid] = edition_effect(sid, bt[sid], used_cfg.get(sid) or {}, cal, kills, d1, d2, run,\n                                               (edition or _edition_cfg)(sid))\n        except Exception as e:\n            notes.append(f\"{sid}: the Edition replay failed ({type(e).__name__}); the other numbers stand\")\n"
  ],
  [
   "def pick_view(views: dict, metric: str = \"S\") -> str:",
   "# ── TRUST_EDITION_20261218 ── (TD-282) the Edition replay\nED_IGNORE = (\"trade_execution_mode\", \"enabled\", \"paper_lots\")   # not rules: which book, on / off, the paper size\n\n\ndef _edition_cfg(sid: str) -> Optional[dict]:\n    \"\"\"The app's current default settings of a strategy (the shipped Edition), a copy; None when it has none.\"\"\"\n    import json\n    try:\n        from app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS\n        c = DEFAULT_STRATEGY_CONFIGS.get(sid)\n        return json.loads(json.dumps(c)) if c else None\n    except Exception:\n        return None\n\n\ndef _rules_key(sid: str, cfg: dict) -> str:\n    \"\"\"The settings as rules, at one lot: two sessions with the same key replay to the same trades.\"\"\"\n    import json\n    from app.trust import trust_replay as TR\n    c = TR.with_lots(sid, {k: v for k, v in (cfg or {}).items() if k not in ED_IGNORE}, 1)\n    return json.dumps(c, sort_keys=True, default=str)\n\n\ndef _leg_net(lg: dict, cm) -> Optional[float]:\n    \"\"\"A replay leg's net at the replay's own size: the runner's figures when it gave them (Velvet folds its wing\n    into the short), else LOCKED v4 on the leg's prices. None while it has no exit.\"\"\"\n    from app.trust import trust_core as TC\n    if lg.get(\"exit_px\") is None or lg.get(\"entry_px\") is None or lg.get(\"exit_dt\") is None:\n        return None\n    if lg.get(\"gross\") is not None:\n        return float(lg[\"gross\"]) - float(lg.get(\"charges\") or 0.0)\n    return TC.leg_pnl(lg[\"direction\"], lg[\"entry_px\"], lg[\"exit_px\"], lg[\"qty\"], cm)[2]\n\n\ndef edition_effect(sid: str, as_run: List[dict], by_day: Dict[str, dict], cal: dict, kills: set,\n                   d1: date, d2: date, run: Callable, ed_cfg: Optional[dict]) -> dict:\n    \"\"\"The backtest of the window's LIVE sessions twice, both at one lot: as the sessions ran (`as_run`, the\n    bridge's replay legs) and at the Edition's settings (`ed_cfg`, replayed here). A leg counts on the session\n    it was ENTERED; a leg still open at the window's end stays out (counted in `open`).\n    -> {\"same\", \"views\": {view: {\"sessions\", \"as_run\", \"edition\", \"diff\", \"diff_per_session\"}}, \"open\", \"note\"}\"\"\"\n    from app.trust import trust_core as TC, trust_replay as TR\n    out = {\"same\": False, \"views\": {}, \"open\": {\"as_run\": 0, \"edition\": 0}, \"note\": \"\"}\n    if not ed_cfg:\n        out[\"note\"] = \"no default settings for this strategy\"\n        return out\n    key = _rules_key(sid, ed_cfg)\n    lo, hi = d1.isoformat(), d2.isoformat()\n    sess = [d for d in TC.live_days(cal, sid, lo, hi)] or sorted(\n        {lg[\"entry_dt\"].date().isoformat() for lg in as_run if lg.get(\"entry_dt\")})\n    # a session with no settings of its own ran on the previous session's (as the replay does)\n    cur, ran = None, {}\n    for d in sorted(set(sess) | set(by_day)):\n        cur = by_day.get(d, cur)\n        ran[d] = cur\n    out[\"same\"] = bool(sess) and all(ran.get(d) is not None and _rules_key(sid, ran[d]) == key for d in sess)\n    if out[\"same\"]:\n        ed = as_run\n        out[\"note\"] = \"every session ran at the Edition's settings\"\n    else:\n        x, every = d1, {}\n        while x <= d2:\n            every[x.isoformat()] = ed_cfg\n            x += timedelta(days=1)\n        ed = TR.to_core_legs(run(sid, d1, d2, every))\n    cm = TC._charges_mod()\n\n    def per_day(legs, which):\n        tot: Dict[str, float] = {}\n        for lg in legs:\n            if not lg.get(\"entry_dt\"):\n                continue\n            n = _leg_net(lg, cm)\n            if n is None or lg[\"exit_dt\"].date().isoformat() > hi:\n                out[\"open\"][which] += 1\n                continue\n            d = lg[\"entry_dt\"].date().isoformat()\n            tot[d] = tot.get(d, 0.0) + n\n        return tot\n    a, e = per_day(as_run, \"as_run\"), (per_day(ed, \"edition\") if not out[\"same\"] else None)\n    if e is None:\n        e = a\n        out[\"open\"][\"edition\"] = out[\"open\"][\"as_run\"]\n    for view in TC.VIEWS:\n        days = [d for d in sess if TC.in_view(view, d, sid, kills, cal)]\n        sa, se = sum(a.get(d, 0.0) for d in days), sum(e.get(d, 0.0) for d in days)\n        n = len(days)\n        out[\"views\"][view] = {\"sessions\": n, \"as_run\": round(sa, 2), \"edition\": round(se, 2),\n                              \"diff\": round(se - sa, 2),\n                              \"as_run_per_session\": round(sa / n, 1) if n else None,\n                              \"edition_per_session\": round(se / n, 1) if n else None,\n                              \"diff_per_session\": round((se - sa) / n, 1) if n else None}\n    return out\n\n\ndef pick_view(views: dict, metric: str = \"S\") -> str:"
  ]
 ],
 "frontend/src/components/analytics/TrustPanel.jsx": [
  [
   "          <div style={{ fontSize: 13, fontWeight: 700, color: colors.text.primary, margin: `${spacing.md}px 0 ${spacing.xs}px` }}>Checks</div>\n",
   "          {/* ── TRUST_EDITION_20261218 ── the same sessions through the backtest at the app's current default settings */}\n          {sids.some((sid) => (((sum.edition || {})[sid] || {}).views || {})[view]) && (\n            <>\n              <div style={{ fontSize: 13, fontWeight: 700, color: colors.text.primary, margin: `${spacing.md}px 0 ${spacing.xs}px` }}>Backtest at today's Edition settings (₹ a session at one lot, {VIEWS.find(([k]) => k === view)[1].toLowerCase()})</div>\n              <div style={{ overflowX: \"auto\" }}>\n                <table style={{ borderCollapse: \"collapse\", width: \"100%\" }}>\n                  <thead><tr><th style={{ ...th, textAlign: \"left\" }}>Strategy</th><th style={th}>Sessions</th><th style={th}>Backtest as it ran</th><th style={th}>Backtest at the Edition</th><th style={th}>Difference</th><th style={{ ...th, textAlign: \"left\" }}>Note</th></tr></thead>\n                  <tbody>\n                    {sids.filter((sid) => (((sum.edition || {})[sid] || {}).views || {})[view]).map((sid) => {\n                      const E = sum.edition[sid];\n                      const v = E.views[view];\n                      const open = (E.open || {}).as_run || (E.open || {}).edition;\n                      return (\n                        <tr key={sid}><td style={{ ...td, textAlign: \"left\", fontWeight: 600 }}>{NAMES[sid] || sid}</td>\n                          <td style={td}>{v.sessions}</td>\n                          <td style={{ ...td, color: gain(v.as_run_per_session) }}>{rs(v.as_run_per_session)}</td>\n                          <td style={{ ...td, color: gain(v.edition_per_session) }}>{rs(v.edition_per_session)}</td>\n                          <td style={{ ...td, color: E.same ? colors.text.muted : gain(v.diff_per_session), fontWeight: 600 }}>{E.same ? \"—\" : rs(v.diff_per_session)}</td>\n                          <td style={{ ...td, textAlign: \"left\", color: colors.text.muted, whiteSpace: \"normal\" }}>{E.note}{open ? `${E.note ? \"; \" : \"\"}trades still open at the end are left out` : \"\"}</td>\n                        </tr>\n                      );\n                    })}\n                  </tbody>\n                </table>\n              </div>\n              <div style={{ fontSize: 11, color: colors.text.muted, marginTop: spacing.xs }}>\n                The Edition is the app's current default settings. A trade counts on the session it was entered. No slippage figure is used here.\n              </div>\n            </>\n          )}\n          <div style={{ fontSize: 13, fontWeight: 700, color: colors.text.primary, margin: `${spacing.md}px 0 ${spacing.xs}px` }}>Checks</div>\n"
  ]
 ]
}
NEW = {
 "backend/app/trust/test_trust_edition.py": "#!/usr/bin/env python3\n# backend/app/trust/test_trust_edition.py — ── TRUST_EDITION_20261218 ── (TD-282) TC-TRUST-0112…0115\n#\n# The Edition replay: the window's LIVE sessions through the backtest twice, as they ran and at the app's\n# current default settings, compared per session and per view. Throw-away folder; no network; no runner\n# (the replay is a stub).\n#\n#   python3 backend/app/trust/test_trust_edition.py\nimport os\nimport shutil\nimport sqlite3\nimport sys\nimport tempfile\nfrom datetime import date, datetime, timedelta, timezone\nfrom pathlib import Path\n\nROOT = Path(tempfile.mkdtemp(prefix=\"trust_edition_test_\"))\nos.environ[\"HOME\"] = str(ROOT / \"home\")\nos.environ[\"USERPROFILE\"] = str(ROOT / \"home\")\n(ROOT / \"home\").mkdir()\nfor _v in (\"SCALP_APP_HOME\", \"DB_PATH\", \"SCALP_DATA_DIR\", \"SCALP_SUPERVISED\"):\n    os.environ.pop(_v, None)\nsys.path.insert(0, str(Path(__file__).resolve().parents[2]))\n\nfrom app.trust import trust_core as TC, trust_job as TJ  # noqa: E402\n\nIST = timezone(timedelta(hours=5, minutes=30))\nFAILS, PASSES = [], [0]\n\n\ndef check(tc, name, cond, detail=\"\"):\n    if cond:\n        PASSES[0] += 1\n        print(f\"  ok   {tc} {name}\")\n    else:\n        FAILS.append(f\"{tc} {name}\")\n        print(f\"  FAIL {tc} {name}  -> {str(detail)[:500]}\")\n\n\ndef ts(day, hms):\n    return int(datetime.fromisoformat(f\"{day} {hms}\").replace(tzinfo=IST).timestamp())\n\n\ndef raw(day, e_px, x_px, x_day=None, x_hm=\"15:15\", sym=\"NIFTY26D2225700CE\", side=\"SELL\", **kw):\n    \"\"\"A replay leg as the runner stub returns it (trust_replay's shape).\"\"\"\n    return dict({\"symbol\": sym, \"side\": side, \"qty\": 65, \"entry_ts\": ts(day, \"09:20:00\"),\n                 \"exit_ts\": ts(x_day or day, x_hm + \":00\") if x_px is not None else None,\n                 \"entry\": e_px, \"exit\": x_px, \"reason\": \"EOD\"}, **kw)\n\n\ndef core(legs, sid=\"IC_V4\"):\n    from app.trust import trust_replay as TR\n    return TR.to_core_legs({\"strategy_id\": sid, \"legs\": legs})\n\n\nCM = TC._charges_mod()\n\n\ndef net(e_px, x_px):\n    return TC.leg_pnl(\"SHORT\", e_px, x_px, 65, CM)[2]\n\n\nD1, D2, D3 = \"2026-12-15\", \"2026-12-16\", \"2026-12-17\"\nA, B = date(2026, 12, 15), date(2026, 12, 17)\nCAL = {(d, \"IC_V4\"): {\"live_status\": \"LIVE\", \"lots\": \"1\", \"clean\": \"Y\" if d != D2 else \"N\"} for d in (D1, D2, D3)}\nOLD, NEW = {\"sl_pct\": 100, \"legs\": [{\"id\": \"L1\", \"lots\": 2}]}, {\"sl_pct\": 80, \"legs\": [{\"id\": \"L1\", \"lots\": 1}]}\ncalls = []\n\n\ndef run_stub(sid, a, b, by_day):\n    calls.append((sid, a, b, dict(by_day)))\n    return {\"strategy_id\": sid, \"legs\": [raw(D1, 100, 60), raw(D2, 100, 95), raw(D3, 100, 70)]}\n\n\n# ── TC-TRUST-0112: as it ran against the Edition ──\nprint(\"as it ran against the Edition\")\nas_run = core([raw(D1, 100, 80), raw(D2, 100, 110), raw(D3, 100, 90)])\nr = TJ.edition_effect(\"IC_V4\", as_run, {D1: OLD}, CAL, set(), A, B, run_stub, NEW)\nwant_a = net(100, 80) + net(100, 110) + net(100, 90)\nwant_e = net(100, 60) + net(100, 95) + net(100, 70)\nv = r[\"views\"][\"ALL\"]\ncheck(\"TC-TRUST-0112\", \"the window is replayed once more, every day at the Edition's settings\",\n      len(calls) == 1 and calls[0][1:3] == (A, B) and set(calls[0][3]) == {D1, D2, D3}\n      and all(c is NEW for c in calls[0][3].values()), calls)\ncheck(\"TC-TRUST-0112\", \"all sessions: both backtests, the difference and the difference per session\",\n      r[\"same\"] is False and v[\"sessions\"] == 3 and abs(v[\"as_run\"] - want_a) < 0.02 and abs(v[\"edition\"] - want_e) < 0.02\n      and abs(v[\"diff\"] - (want_e - want_a)) < 0.03 and abs(v[\"diff_per_session\"] - (want_e - want_a) / 3) < 0.06, v)\nc = r[\"views\"][\"CLEAN\"]\ncheck(\"TC-TRUST-0112\", \"the clean view leaves out the session the calendar does not mark clean\",\n      c[\"sessions\"] == 2 and abs(c[\"as_run\"] - (net(100, 80) + net(100, 90))) < 0.02\n      and abs(c[\"edition\"] - (net(100, 60) + net(100, 70))) < 0.02, c)\nk = TJ.edition_effect(\"IC_V4\", as_run, {D1: OLD}, CAL, {(D3, \"IC_V4\")}, A, B, run_stub, NEW)[\"views\"]\ncheck(\"TC-TRUST-0112\", \"a kill-button session is out of the two other views\",\n      k[\"ALL\"][\"sessions\"] == 3 and k[\"EXCL_KILL\"][\"sessions\"] == 2 and k[\"CLEAN\"][\"sessions\"] == 1, k)\n\n# ── TC-TRUST-0113: sessions that already ran at the Edition ──\nprint(\"already at the Edition\")\n\n\ndef boom(*a):\n    raise AssertionError(\"replayed\")\n\n\nsame = dict(NEW, trade_execution_mode=\"LIVE\", enabled=True, paper_lots=3, legs=[{\"id\": \"L1\", \"lots\": 5}])\nr = TJ.edition_effect(\"IC_V4\", as_run, {D1: same}, CAL, set(), A, B, boom, NEW)\ncheck(\"TC-TRUST-0113\", \"the same rules at another size or mode are the same settings: nothing is replayed again\",\n      r[\"same\"] is True and r[\"views\"][\"ALL\"][\"diff\"] == 0 and r[\"views\"][\"ALL\"][\"edition\"] == r[\"views\"][\"ALL\"][\"as_run\"]\n      and \"Edition\" in r[\"note\"], r)\ncalls.clear()\nr = TJ.edition_effect(\"IC_V4\", as_run, {D1: same, D3: OLD}, CAL, set(), A, B, run_stub, NEW)\ncheck(\"TC-TRUST-0113\", \"one session on other rules is enough to replay\", r[\"same\"] is False and len(calls) == 1)\ncalls.clear()\nr = TJ.edition_effect(\"IC_V4\", as_run, {D2: same}, CAL, set(), A, B, run_stub, NEW)\ncheck(\"TC-TRUST-0113\", \"a session with no settings recorded is not taken as the Edition's\", r[\"same\"] is False and len(calls) == 1)\nr = TJ.edition_effect(\"IC_V4\", as_run, {D1: OLD}, CAL, set(), A, B, boom, None)\ncheck(\"TC-TRUST-0113\", \"a strategy without default settings: said, nothing replayed\", r[\"views\"] == {} and r[\"note\"], r)\n\n# ── TC-TRUST-0114: which legs count ──\nprint(\"which legs count\")\n\n\ndef run_open(sid, a, b, by_day):\n    return {\"strategy_id\": sid, \"legs\": [\n        raw(D1, 100, 60, x_day=D2),                         # carried: counts on the session it was entered\n        raw(D2, 100, None),                                 # still open\n        raw(D3, 100, 70, x_day=\"2026-12-18\"),               # closed after the window\n        raw(D3, 50, 40, gross=1000.0, charges=120.0),       # the runner's own money (a folded wing)\n        raw(D1, 5, 4, sym=\"SYNWING\", synthetic=True)]}      # a synthetic contract never counts\n\n\nr = TJ.edition_effect(\"IC_V4\", as_run, {D1: OLD}, CAL, set(), A, B, run_open, NEW)\ncheck(\"TC-TRUST-0114\", \"a carried leg counts on its entry session; open and later-closed legs are left out and counted\",\n      abs(r[\"views\"][\"ALL\"][\"edition\"] - (net(100, 60) + 880.0)) < 0.02 and r[\"open\"] == {\"as_run\": 0, \"edition\": 2}, r)\nno_cal = TJ.edition_effect(\"IC_V4\", as_run, {D1: OLD}, {}, set(), A, B, run_stub, NEW)[\"views\"][\"ALL\"]\ncheck(\"TC-TRUST-0114\", \"with no calendar the sessions are the days the as-run backtest entered\", no_cal[\"sessions\"] == 3, no_cal)\n\n# ── TC-TRUST-0115: in a run ──\nprint(\"in a run\")\ned = TJ._edition_cfg(\"VET_V1\")\nfrom app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS as DSC  # noqa: E402\ncheck(\"TC-TRUST-0115\", \"the Edition is the app's current default settings, as a copy\",\n      ed == DSC[\"VET_V1\"] and ed is not DSC[\"VET_V1\"] and all(TJ._edition_cfg(s) for s in (\"IC_V2\", \"IC_V4\", \"TMA_V2\", \"TSG_V2\"))\n      and TJ._edition_cfg(\"NOPE_V9\") is None)\nkit = ROOT / \"kit\"\n(kit / \"db\").mkdir(parents=True)\nc = sqlite3.connect(kit / \"db\" / \"app.db\")\nc.execute(\"\"\"CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, token INT, entry_time INT,\n  entry_price REAL, qty INT, buy_order_id TEXT, sl_price REAL, sl_order_id TEXT, tp_price REAL, tp_mode TEXT,\n  state TEXT, exit_time INT, exit_price REAL, exit_order_id TEXT, exit_reason TEXT, created_at INT,\n  trade_direction TEXT, group_id TEXT, trade_class TEXT)\"\"\")\nfor i, (d, x) in enumerate(((D1, 82.0), (D3, 91.0))):\n    c.execute(\"INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)\",\n              (f\"t{i}\", \"IC_V4\", \"L1\", \"NIFTY26D2225700CE\", 1, ts(d, \"09:20:04\"), 100.5, 65, f\"E{i}\", 0, None, 0, \"MANUAL\",\n               \"CLOSED\", ts(d, \"15:15:03\"), x, f\"X{i}\", \"EOD\", 0, \"SHORT\", f\"g{i}\", \"L1\"))\nc.commit()\nc.close()\nrec = ROOT / \"rec.db\"\nc = sqlite3.connect(rec)\nc.execute(\"CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INT, open REAL, high REAL, low REAL, close REAL, expiry TEXT)\")\nc.commit()\nc.close()\ncalls.clear()\nout = TJ.analyse(kit, D1, D3, recorder=rec, cfg_by_sid={\"IC_V4\": {D1: OLD}}, edition=lambda sid: NEW,\n                 replay=lambda sid, a, b, by_day: (run_stub(sid, a, b, by_day) if all(v is NEW for v in by_day.values())\n                                                   else {\"strategy_id\": sid, \"legs\": [raw(D1, 100, 80), raw(D3, 100, 90)]}))\ne = (out[\"summary\"].get(\"edition\") or {}).get(\"IC_V4\") or {}\ncheck(\"TC-TRUST-0115\", \"a run stores the Edition replay beside S and the gap\",\n      len(calls) == 1 and e.get(\"same\") is False and e[\"views\"][\"ALL\"][\"sessions\"] == 2\n      and abs(e[\"views\"][\"ALL\"][\"as_run\"] - (net(100, 80) + net(100, 90))) < 0.02\n      and abs(e[\"views\"][\"ALL\"][\"edition\"] - (net(100, 60) + net(100, 70))) < 0.02 and \"IC_V4\" in out[\"summary\"][\"G\"], e)\n\n\ndef bad(sid, a, b, by_day):\n    if all(v is NEW for v in by_day.values()):\n        raise RuntimeError(\"x\")\n    return {\"strategy_id\": sid, \"legs\": [raw(D1, 100, 80), raw(D3, 100, 90)]}\n\n\nout = TJ.analyse(kit, D1, D3, recorder=rec, cfg_by_sid={\"IC_V4\": {D1: OLD}}, edition=lambda sid: NEW, replay=bad)\ncheck(\"TC-TRUST-0115\", \"an Edition replay that fails is noted and the other numbers stand\",\n      \"IC_V4\" not in out[\"summary\"][\"edition\"] and \"IC_V4\" in out[\"summary\"][\"G\"]\n      and any(\"Edition replay failed\" in n for n in out[\"notes\"]), out[\"notes\"])\n\nshutil.rmtree(ROOT, ignore_errors=True)\nprint(f\"\\n{PASSES[0]} passed, {len(FAILS)} failed\")\nif FAILS:\n    for x in FAILS:\n        print(\"  FAILED:\", x)\n    sys.exit(1)\nprint(\"ALL PASSED\")\n"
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
    home = tempfile.mkdtemp(prefix="trust_edition_")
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
