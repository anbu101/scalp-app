#!/usr/bin/env python3
# apply_live_fill.py — fence LIVE_FILL_20261229 (TD-419, DEF-406)
# 29 Dec 2026, Anbu: the BACKTEST of Beacon (BB_V3) and Sphinx (SNX_V1) buys and sells on time at the moment live trades: the OPEN of the minute after the
# signal. WAS: that minute's CLOSE, up to a minute later than live. Live and Paper do not change; no rule, stop, target or slippage changes.
#   * setting fill_moment for both: "open" (default) or "close" (the older way, the same trades to the last paisa). On the form: "Buys and timed sales at".
#   * a stored run or a form with settings of its own from before the setting is read as "close", so it repeats as it was; no settings or a few = "open".
#   * a stop (Sphinx: target too) touched in the buying minute now counts, as live; a night or weekend trade is bought and sold at opens too.
#   * a sale price without a candle is worked out from the opens of its minute or from earlier prices, never from anything after.
#   * Beacon's weekend call is kept when its strike is not stored the next session (it was left out: a look ahead that hid one loss of 87,839, March 2026).
#   * the slippage report compares the real orders of the two with the open as well.
# Run: python3 apply_live_fill.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'LIVE_FILL_20261229'
PARENTS = {'backend/app/backtest/bb3/backtest_bb3_runner.py': 'INDEX_HISTORY_20261228',
 'backend/app/backtest/bb3/beacon_sim.py': 'BB3_DEEP_EXIT_20261226',
 'backend/app/backtest/bb3/test_bb3_runner.py': 'INDEX_HISTORY_20261228',
 'backend/app/backtest/bb3/test_beacon_core.py': 'BB3_BACKTEST_20261226',
 'backend/app/backtest/snx/backtest_snx_runner.py': 'SNX_WEEKEND_20261229',
 'backend/app/backtest/snx/sphinx_data.py': 'SNX_V1_20261228',
 'backend/app/backtest/snx/sphinx_sim.py': 'SNX_WEEKEND_20261229',
 'backend/app/backtest/snx/test_snx_runner.py': 'SNX_WEEKEND_20261229',
 'backend/app/engine/bb_v3/beacon_live.py': 'BB3_PAPER_20261226',
 'backend/app/engine/bb_v3/beacon_manager.py': 'LIVE_DAY1_20261229',
 'backend/app/engine/bb_v3/test_beacon_engine.py': 'BB3_LIVE_20261229',
 'backend/app/engine/bb_v3/test_beacon_live.py': 'BB3_PAPER_20261226',
 'backend/app/engine/snx_v1/sphinx_live.py': 'SNX_WEEKEND_20261229',
 'backend/app/engine/snx_v1/sphinx_manager.py': 'SNX_BROKER_STOP_20261229',
 'backend/app/trust/test_trust_plain.py': 'SLIP_REPORT_20261229',
 'backend/app/trust/trust_core.py': 'SLIP_REPORT_20261229',
 'backend/app/trust/trust_live.py': 'SLIP_REPORT_20261229',
 'frontend/src/pages/backtest/BeaconBacktest.jsx': 'SNX_V1_20261228',
 'frontend/src/pages/backtest/RunComparison.jsx': 'SNX_WEEKEND_20261229',
 'frontend/src/pages/backtest/SphinxBacktest.jsx': 'SNX_WEEKEND_20261229',
 'frontend/src/pages/backtest/beaconConfig.js': 'BB3_BACKTEST_20261226',
 'frontend/src/pages/backtest/sphinxConfig.js': 'SNX_WEEKEND_20261229',
 'frontend/uitest/test_ui_bb3.py': 'BB3_BACKTEST_20261226',
 'frontend/uitest/test_ui_snx.py': 'SNX_WEEKEND_20261229'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_live_fill.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/backtest/bb3", "backend/app/backtest/snx", "backend/app/backtest/replay", "backend/app/engine/bb_v3/test_beacon_live.py",
         "backend/app/engine/bb_v3/test_beacon_engine.py", "backend/app/engine/snx_v1/test_sphinx_engine.py", "backend/app/trust/test_trust_plain.py"]
EDITS = {
    'backend/app/backtest/bb3/backtest_bb3_runner.py': [
        ('#   R3  Fills as in the study: buy at the close of the next minute the option traded (signal + 1 .. + 5);\n#       sell at the close of the first traded minute from the exit minute (up to 4 later, else up to 15\n#       later = "late", else worked out from the future, the calls and the puts of that minute = "estimated",\n#       marked Amb; ── BB3_DEEP_EXIT_20261226 ── before 26 Dec 2026 from the index, which was too high, DEF-323).\n',
         '#   R3  Fills (beacon_sim.py). ── LIVE_FILL_20261229 ── fill_moment "open" (default): buy at the open of the first\n#       minute the option traded in (signal + 1 .. + 5), sell at the open of the exit minute, the moments the\n#       live engine trades. "close": at those minutes\' closes, as in the study and in every run until 29 Dec 2026;\n#       a whole form or stored run without the field is such a run and keeps "close", a call that names only a\n#       few fields has the default. A sale waits up to 15 minutes for a candle (after the first minute, with\n#       "close" after the fourth = "late"), else the price is worked out from the future, the calls and the puts\n#       of that minute = "estimated", marked Amb; ── BB3_DEEP_EXIT_20261226 ── before 26 Dec 2026 from the index, which was too high, DEF-323).\n'),
        ('DEFAULTS: dict = {**core.FLAT_DEFAULTS, "slippage_rs": 2.0}\n',
         'DEFAULTS: dict = {**core.FLAT_DEFAULTS, "slippage_rs": 2.0, "fill_moment": "open"}\nFILL_MOMENTS = ("open", "close")           # ── LIVE_FILL_20261229 ── the open of a minute = when the live engine trades; its close = runs from before\n'),
        ('_TIMES = tuple(k for k, v in DEFAULTS.items() if isinstance(v, str))\n',
         '_TIMES = tuple(k for k, v in DEFAULTS.items() if isinstance(v, str) and k != "fill_moment")\n'),
        ('    cfg = {**DEFAULTS, **{k: v for k, v in (override or {}).items() if k in DEFAULTS}}\n    bad: List[str] = []\n',
         '    cfg = {**DEFAULTS, **{k: v for k, v in (override or {}).items() if k in DEFAULTS}}\n    if override and "fill_moment" not in override and set(DEFAULTS) - {"fill_moment"} <= set(override):\n        cfg["fill_moment"] = "close"        # ── LIVE_FILL_20261229 ── a run from before the setting repeats as it was\n    bad: List[str] = []\n'),
        ('            cfg[k] = core.hm(m)\n    return cfg, (bad[0] if bad else _refuse(cfg))\n',
         '            cfg[k] = core.hm(m)\n    cfg["fill_moment"] = str(cfg["fill_moment"] or "").strip().lower()      # ── LIVE_FILL_20261229 ──\n    if cfg["fill_moment"] not in FILL_MOMENTS:\n        bad.append(f"fill_moment must be open (the moment live trades) or close (the minute\'s close, older runs) (got {cfg[\'fill_moment\']!r})")\n    return cfg, (bad[0] if bad else _refuse(cfg))\n'),
        ('        res = sim.run(sessions, ncfg, slip=slip, qty=qty,\n',
         '        res = sim.run(sessions, ncfg, slip=slip, qty=qty, live=cfg["fill_moment"] == "open",\n'),
    ],
    'backend/app/backtest/bb3/beacon_sim.py': [
        ('Fills, as the study priced them: a decision at the close of minute m buys at the close of the next\nminute in which the option traded (m + 1 .. m + 5); a planned exit at minute q sells at the close of\nthe first traded minute from q (up to 4 later, else up to 15 later, else a value worked out from the\nother prices of that minute, see modelled()). A resting stop fills at the stop, or at the minute\'s open when it opened\nthrough it. "live" = the price of the moment instead: buy at the open of minute m + 1, sell at the\nopen of the minute after the exit candle.\n',
         "Fills. A resting stop fills at the stop, or at the minute's open when it opened through it. The rest has two ways:\n\nlive=True (── LIVE_FILL_20261229 ── what the runner uses unless the settings say otherwise), the moment the live engine trades:\n  * a decision at the close of minute m buys at the open of the first minute m + 1 .. m + 5 the option traded in\n  * the stop counts from the buying minute on (its low comes after its open)\n  * a planned exit at minute q sells at the open of the first minute q .. q + 15 the option traded in, before a stop met later\n    in q; without one, at a value worked out from the opens of minute q, see modelled()\n  * after a stop in minute q the next buy is minute q + 1's: the signal acted on at the start of q found the option still held\n  * the weekend call the same way; one whose strike is not stored the next session is sold at the worked-out value\nlive=False, as the study priced them (runs from before 29 Dec 2026): the same decisions at the CLOSE of those minutes, up to a\nminute after the live engine has traded; the stop counts from the minute after the buy.\n"),
        ('def _traded(c):\n    return c is not None and (c[4] or 0) > 0 and c[3] is not None and math.isfinite(c[3])\n',
         'def _traded(c, at=3):\n    """Did the option trade in this candle? at: the price that must be there, 3 the close, 0 the open."""\n    return c is not None and (c[4] or 0) > 0 and c[at] is not None and math.isfinite(c[at])\n'),
        ('            if c is not None and (c[4] or 0) > 0 and c[0] is not None and math.isfinite(c[0]):\n',
         '            if _traded(c, 0):\n'),
        ('        return None, None\n\n',
         '        return None, None\n\n    def first_open(self, K, side, m, wait=4):\n        """── LIVE_FILL_20261229 ── the first minute m .. m + wait the option traded in, or None."""\n        return next((q for q in range(m, min(m + wait + 1, NB)) if _traded(self.cell(K, side, q), 0)), None)\n\n    def seen_px(self, K, side, m):\n        """── LIVE_FILL_20261229 ── the price known at the start of minute m: its open, else the last close of the two minutes before."""\n        c = self.cell(K, side, m)\n        if _traded(c, 0):\n            return float(c[0])\n        return next((float(c[3]) for c in (self.cell(K, side, q) for q in (m - 1, m - 2)) if _traded(c)), None)\n\n'),
        ('def future(ch, S, q):\n',
         'def future(ch, S, q, at=3):\n'),
        ('    middle value of the strikes within 300 points of the index where both traded in minute q. None below three."""\n',
         '    middle value of the strikes within 300 points of the index where both traded in minute q. None below three.\n    at: 3 the closes of the minute, 0 its opens."""\n'),
        ('            if _traded(a) and _traded(b):\n                v.append(k + float(a[3]) - float(b[3]))\n',
         '            if _traded(a, at) and _traded(b, at):\n                v.append(k + float(a[at]) - float(b[at]))\n'),
        ('def modelled(ch, spot_c, K, side, q):\n',
         'def modelled(ch, spot_c, K, side, q, at=3):\n'),
        ('    stays for a minute without three call-and-put pairs near the money."""\n',
         '    stays for a minute without three call-and-put pairs near the money.\n    ── LIVE_FILL_20261229 ── at=0: from the opens of minute q (spot_c = the index opens), so from nothing later than the sale."""\n'),
        ('    fut = future(ch, S, q)\n',
         '    fut = future(ch, S, q, at)\n'),
        ('        far = [(abs(k - K), k, float(c[3])) for k, c in ((k, ch.cell(k, "PE" if call else "CE", q))\n                                                         for (k, sd) in ch.opt if sd != side) if _traded(c)]\n',
         '        far = [(abs(k - K), k, float(c[at])) for k, c in ((k, ch.cell(k, "PE" if call else "CE", q))\n                                                         for (k, sd) in ch.opt if sd != side) if _traded(c, at)]\n'),
        ('        p0 = ch.px(k, side, q, fwd=2)\n',
         '        p0 = ch.px(k, side, q, fwd=2) if at == 3 else ch.seen_px(k, side, q)\n'),
        ('def _open_exit(ch, spot_c, K, side, q):\n',
         'def _open_exit(ch, spot_o, K, side, q):\n    """── LIVE_FILL_20261229 ── a sale at the start of minute q. spot_o: the index opens."""\n'),
        ('    return exit_px(ch, spot_c, K, side, q)\n',
         '    return modelled(ch, spot_o, K, side, q, at=0), "modelled"\n'),
        ('    """Hold strike K bought at minute mi until the planned exit mo, the stop, or the slow exit.\n    slow_dir(q) -> True / False / None: the n-minute spot candle completed at minute q closed above\n    its SuperTrend. -> (entry, exit, exit minute, reason, how) or None."""\n',
         '    """Hold strike K bought at minute mi until the planned exit mo, the stop, or the slow exit.\n    spot_c: the index closes, with live the index opens (only a worked-out price reads them).\n    slow_dir(q) -> True / False / None: the n-minute spot candle completed at minute q closed above\n    its SuperTrend. -> (entry, exit, exit minute, reason, how, entry minute) or None."""\n'),
        ('        c = ch.cell(K, side, mi)\n        if c is None or not (c[4] or 0) > 0 or c[0] is None or not math.isfinite(c[0]):\n',
         "        mi = ch.first_open(K, side, mi)                   # ── LIVE_FILL_20261229 ── as long as the study's fill waits\n        if mi is None or mi >= mo:\n"),
        ('        px = float(c[0])\n',
         '        px = float(ch.cell(K, side, mi)[0])\n'),
        ('            if cnd is not None and h.stop is not None and cnd[2] <= h.stop and cnd[3] < px:\n',
         '            if cnd is not None and h.stop is not None and cnd[2] <= h.stop:\n'),
        ('    return px, b, qx, why, fb\n',
         '    return px, b, qx, why, fb, mi\n'),
        ('    def mk(i, j, K, off, a, b, fb, m_in, m_out, leg, side, why):\n',
         '    def mk(i, j, K, off, a, b, fb, m_in, m_out, leg, side, why, first):\n        """first: the minute the order goes in; m_in: the one it was filled in."""\n        ii = days[i]["o" if live else "c"]; io = days[j]["o" if live and why != "stop" else "c"]\n'),
        ('                "idx_in": days[i]["c"][min(m_in, NB - 1)], "idx_out": days[j]["c"][min(m_out, NB - 1)]}\n',
         '                "from_ts": ts(i, first), "free_ts": ts(j, m_out) + (60 if live and why == "stop" else 0),\n                "idx_in": ii[min(m_in, NB - 1)], "idx_out": io[min(m_out, NB - 1)]}\n'),
        ('                wk = walk(ch, days[i]["c"], K, side, mi, mo, stop_frac, slow, sdir, eod, live=live, worst=worst)\n',
         '                wk = walk(ch, days[i]["o" if live else "c"], K, side, mi, mo, stop_frac, slow, sdir, eod, live=live, worst=worst)\n'),
        ('                px, bx, qx, why, fb = wk\n                t = mk(i, i, K, off, px, bx, fb, mi, qx, leg, side, why)\n',
         '                px, bx, qx, why, fb, m_in = wk\n                t = mk(i, i, K, off, px, bx, fb, m_in, qx, leg, side, why, mi)\n'),
        ('                mi = bm + late\n                px = ch.px(K, "CE", mi)\n                if px is None or not ch2.has(K, "CE"):\n',
         '                mi = m_in = bm + late\n                if live:                                  # ── LIVE_FILL_20261229 ── the opens, and no look at what is stored tomorrow\n                    m_in = ch.first_open(K, "CE", mi)\n                    px = None if m_in is None else float(ch.cell(K, "CE", m_in)[0])\n                else:\n                    px = ch.px(K, "CE", mi)\n                if px is None or not (live or ch2.has(K, "CE")):\n'),
        ('                q, fb = exit_px(ch2, days[i + 1]["c"], K, "CE", sm + late)\n',
         '                if live:\n                    q, fb = _open_exit(ch2, days[i + 1]["o"], K, "CE", sm + late)\n                else:\n                    q, fb = exit_px(ch2, days[i + 1]["c"], K, "CE", sm + late)\n'),
        ('                    c = ch.cell(K, "CE", mi)\n',
         '                    c = ch.cell(K, "CE", m_in)\n'),
        ('                t = mk(i, i + 1, K, off, px, q, fb, mi, sm + late, "weekend", "CE", "time")\n',
         '                t = mk(i, i + 1, K, off, px, q, fb, m_in, sm + late, "weekend", "CE", "time", mi)\n'),
        ('    cand.sort(key=lambda t: t["entry_ts"])\n',
         '    cand.sort(key=lambda t: t["from_ts"])\n'),
        ('        if not book.free(t["entry_ts"]):\n',
         '        if not book.free(t["from_ts"]):\n'),
        ('        res.append(t); book.opened(t["exit_ts"]); book.closed(t["leg"], t["day"], t["net"])\n',
         '        res.append(t); book.opened(t["free_ts"]); book.closed(t["leg"], t["day"], t["net"])\n'),
    ],
    'backend/app/backtest/bb3/test_bb3_runner.py': [
        ('# ── INDEX_HISTORY_20261228 ── TC-BB3-0105…0108\n#\n',
         '# ── INDEX_HISTORY_20261228 ── TC-BB3-0105…0108\n# ── LIVE_FILL_20261229 ── TC-BB3-0170…0179 (buys and timed sales at the live moment, and the older way)\n#\n'),
        ('        raw_in = bar(t.tradingsymbol, t.entry_ts)[3]\n',
         '        at = 0 if r["config"]["fill_moment"] == "open" else 3      # ── LIVE_FILL_20261229 ── the price of a buy and a planned sale\n        raw_in = bar(t.tradingsymbol, t.entry_ts)[at]\n'),
        ('            raw_out = b[3]\n',
         '            raw_out = b[at]\n'),
        ('        s_in, s_out = TRUTH[(d, mi)][3], TRUTH[(d2, mo)][3]\n',
         '        s_in, s_out = TRUTH[(d, mi)][at], TRUTH[(d2, mo)][3 if t.exit_reason == "SL" else at]\n'),
        ('check("TC-BB3-0020", f"each of the {len(T)} trades buys at the close of the minute after its signal and sells at the close of its exit minute, "\n',
         'check("TC-BB3-0020", f"each of the {len(T)} trades buys at the open of the minute after its signal and sells at the open of its exit minute, "\n'),
        ('\nprint("── index days the first download left behind ──")\n',
         '\n# ── LIVE_FILL_20261229 ──\nprint("── the fill moment ──")\nlate_ = run(fill_moment="close")\nsold_ = lambda r: {(t.entry_ts, t.tradingsymbol): t for t in r["trades"]}      # noqa: E731\nA_, B_ = sold_(base), sold_(late_)\nboth_ = [(A_[k], B_[k]) for k in A_.keys() & B_.keys()]\ncheck("TC-BB3-0170", "the older way buys and sells at the close of the same minutes, every price, charge and rupee worked out again; the two ways take mostly the same trades at other prices",\n      recheck(late_) == [] and base["config"]["fill_moment"] == "open" and late_["config"]["fill_moment"] == "close" and len(both_) >= .7 * len(T)\n      and all(a.entry_price != b.entry_price for a, b in both_) and {t.leg for t, _ in both_} == set(legs), (recheck(late_)[:2], len(both_), len(T)))\nold_form = {k: v for k, v in DEFAULTS.items() if k != "fill_moment"}\nread_as = {n: merge_cfg(o)[0]["fill_moment"] for n, o in (("whole", old_form), ("whole, changed", {**old_form, "lots": 3}), ("whole, named", {**old_form, "fill_moment": "open"}),\n                                                       ("none", None), ("empty", {}), ("a few fields", {"lots": 3}), ("typed", {"fill_moment": " Close "}))}\nagain = run(**old_form)\ncheck("TC-BB3-0171", "a stored run or form from before the setting repeats with its own fill, the minute\'s close; no settings or only a few have the live moment; another word is refused",\n      read_as == {"whole": "close", "whole, changed": "close", "whole, named": "open", "none": "open", "empty": "open", "a few fields": "open", "typed": "close"}\n      and [vars(t) for t in again["trades"]] == [vars(t) for t in late_["trades"]] and "fill_moment must be open" in merge_cfg({"fill_moment": "best"})[1], read_as)\n\nprint("── index days the first download left behind ──")\n'),
        ('      len(sls) >= 3 and recheck(tight, {"call": 1, "put": 1}) == [] and all(t.sl is not None for t in sls), recheck(tight, {"call": 1, "put": 1})[:3])\n',
         '      len(sls) >= 3 and any(t.entry_ts == t.exit_ts for t in sls) and recheck(tight, {"call": 1, "put": 1}) == [] and all(t.sl is not None for t in sls), recheck(tight, {"call": 1, "put": 1})[:3])\n'),
    ],
    'backend/app/backtest/bb3/test_beacon_core.py': [
        ('\nprint(f"{\'FAILED \' + \' \'.join(FAILS) if FAILS else \'all passed\'}")\n',
         '\n# ── LIVE_FILL_20261229 ── one trade by hand: 47,000 put or call, minute by minute (open, high, low, close, units)\ndef one_opt(cells, side="CE", K=45000):\n    return SIM.Chain({"date": date(2024, 3, 7), "expiry": "2024-03-27", "opt": {(K, side): cells}})\n\n\nflat = {m: (100.0, 102.0, 99.0, 101.0, 500) for m in range(10, 60)}\ngo = lambda cells, live, mo=40, stop=.15: SIM.walk(one_opt(cells), IX, 45000, "CE", 11, mo, stop, None, None, 365, live=live)      # noqa: E731\ndip = {**flat, 11: (100.0, 110.0, 84.0, 108.0, 500)}\ncheck("TC-BB3-0172", "a stop touched in the buying minute sells at the stop in that minute, also when the minute closes above the buy; the older way buys at that minute\'s close and looks from the next minute on",\n      go(dip, True) == (100.0, 85.0, 11, "stop", None, 11) and go(dip, False)[2:4] == (40, "time") and go(dip, False)[0] == 108.0, (go(dip, True), go(dip, False)))\ngap = {m: v for m, v in flat.items() if m not in (11, 12)}\ngap[13], gap[14] = (90.0, 95.0, 89.0, 94.0, 0), (91.0, 96.0, 90.0, 95.0, 500)\nnone5 = {m: v for m, v in flat.items() if m > 15}\ncheck("TC-BB3-0173", "an option that did not trade in the next minute is bought at the open of the first one it traded in (a candle nobody traded at is none), up to five after the signal, and that is its buying minute; none, or not before the exit = no trade",\n      go(gap, True)[0] == 91.0 and go(gap, True)[5] == 14 and go({m: v for m, v in flat.items() if m >= 15}, True)[5] == 15 and go(none5, True) is None and go(gap, True, mo=14) is None, go(gap, True))\nstop_at_exit = {**flat, 40: (100.0, 101.0, 50.0, 60.0, 500)}\ncheck("TC-BB3-0174", "a planned sale at the open of its minute comes before a stop met later in that minute; the older way meets the stop",\n      go(stop_at_exit, True)[1:4] == (100.0, 40, "time") and go(stop_at_exit, False)[3] == "stop" and go({**flat, 40: None}, True)[1:5] == (100.0, 40, "time", "late"), go(stop_at_exit, True))\n\n# a sale without a candle: the opens of the minute, nothing later. Every close of minute 100 and all of 101 and 102 are wild\nwild = chain()\nfor k_, cs in wild.opt.items():\n    cs[100] = (cs[100][0], 9999.0, 0.05, 9999.0, 500)\n    cs[101] = cs[102] = (9999.0,) * 4 + (500,)\nv_open = SIM._open_exit(wild, IX, 47500, "PE", 100)\nfew = SIM.Chain({"date": date(2024, 3, 7), "expiry": "2024-03-27", "opt": {(46000, "PE"): {99: (true(46000, "PE"),) * 4 + (500,), 101: (9999.0,) * 4 + (500,)}}})\nv_few = SIM._open_exit(few, IX, 47500, "PE", 100)\ncheck("TC-BB3-0175", "a sale price that has to be worked out uses the opens of its minute, else prices from before it: closes of that minute and later prices change nothing",\n      v_open[1] == v_few[1] == "modelled" and abs(v_open[0] - true(47500, "PE")) < 1 and 2490 < v_few[0] < 2700, (v_open, v_few, true(47500, "PE")))\n\n# whole days: which trade may follow which, and the weekend call\nimport app.engine.bb_v3.beacon_core as BC                                # noqa: E402\nD1, D2 = date(2024, 3, 8), date(2024, 3, 11)\nspot_ = {m: (45000.0 + m, 45001.0 + m, 44999.0 + m, 45000.5 + m) for m in range(375)}\nday_ = lambda d, opt: {"date": d, "epoch": 0 if d == D1 else 3 * 86400, "spot": spot_, "expiry": "2024-03-27", "opt": opt}      # noqa: E731\n\n\ndef world(sigs, opt1, opt2=None, weekend=False, live=True):\n    """The simulation with the signals given by hand: [(signal minute, exit candle\'s minute)] for calls of the first day."""\n    keep_ = BC.lane_day, BC.weekend_ok, BC.pick_strike\n    calls_ = iter([[{"sig": a, "exit": b} for a, b in sigs], []])\n    BC.lane_day, BC.weekend_ok, BC.pick_strike = lambda *a, **k: next(calls_, []), lambda *a, **k: weekend, lambda *a, **k: (45000, 0)\n    try:\n        return SIM.run([day_(D1, opt1), day_(D2, opt2 or {})], {"puts": {"on": False}, "guard": {"on": False}}, slip=0.0, qty=1, live=live, start=D1, end=D1)\n    finally:\n        BC.lane_day, BC.weekend_ok, BC.pick_strike = keep_\n\n\nmins = lambda r: [(t["entry_ts"] // 60 - 555, t["exit_ts"] // 60 % 1440 - 555, t["why"]) for t in r["trades"]]      # noqa: E731\nC1 = {(45000, "CE"): {m: (100.0, 102.0, 99.0, 101.0, 500) for m in range(375)}}\nhit = {(45000, "CE"): {**C1[(45000, "CE")], 50: (100.0, 100.0, 60.0, 70.0, 500)}}\ncheck("TC-BB3-0176", "after a stop in minute 50 the signal acted on at the start of 50 is gone (the option was still held), the one acted on at 51 counts; after a planned sale at the open of 50 a buy in the same minute does",\n      mins(world([(20, 200), (49, 90)], hit)) == [(21, 50, "stop")] and mins(world([(20, 200), (50, 90)], hit)) == [(21, 50, "stop"), (51, 91, "time")]\n      and mins(world([(20, 49), (49, 90)], C1)) == [(21, 50, "time"), (50, 91, "time")], mins(world([(20, 200), (49, 90)], hit)))\nN1 = {(45000, "CE"): {**C1[(45000, "CE")], 366: (120.0, 130.0, 110.0, 125.0, 500)}}\nN2 = {(45000, "CE"): {4: (1.0, 1.0, 1.0, 1.0, 500), 5: (150.0, 170.0, 140.0, 160.0, 500)}}\nw_ = lambda o2, live=True, o1=N1: world([], o1, o2, weekend=True, live=live)["trades"]      # noqa: E731\nother = {(k, sd): {5: (true(k, sd),) * 4 + (500,)} for k in range(45100, 46500, 100) for sd in ("CE", "PE")}\nlate1 = {(45000, "CE"): {m: v for m, v in N1[(45000, "CE")].items() if m not in (366, 367)}}\ngot_ = [w_(N2)[0], w_(N2, live=False)[0], w_(N2, o1=late1)[0], w_(other)[0]]\ncheck("TC-BB3-0177", "the weekend call is bought at the open of 15:21 (or of the first minute it trades in after it) and sold at the open of 09:20; the older way at both closes",\n      [(t["raw_in"], t["raw_out"]) for t in got_[:3]] == [(120.0, 150.0), (125.0, 160.0), (100.0, 150.0)] and got_[2]["entry_ts"] // 60 - 555 == 368\n      and (got_[0]["idx_in"], got_[0]["idx_out"]) == (45366.0, 45005.0), [(t["raw_in"], t["raw_out"]) for t in got_])\ncheck("TC-BB3-0178", "a weekend call whose strike has left the stored history by the next session is sold at a worked-out price: live could not have known it; the older way left the trade out",\n      got_[3]["fallback"] == "modelled" and 0 < got_[3]["raw_out"] < 1000 and w_(other, live=False) == [], got_[3])\n\nprint(f"{\'FAILED \' + \' \'.join(FAILS) if FAILS else \'all passed\'}")\n'),
    ],
    'backend/app/backtest/snx/backtest_snx_runner.py': [
        ("#   R3  Fills, stops, the timed sale and the one-position book: see sphinx_sim.py (the study's CLOSE rule).\n",
         '#   R3  Fills, stops, the timed sale and the one-position book: see sphinx_sim.py. ── LIVE_FILL_20261229 ── fill_moment "open" (default) = buys\n#       and timed sales at the open of the minute after the signal, when the live engine trades; "close" = at that minute\'s\n#       close, as the study did and every run did until 29 Dec 2026. A whole form or stored run without the field is such a run\n#       and keeps "close"; a call that names only a few fields has the default.\n'),
        ('DEFAULTS: dict = {**core.FLAT_DEFAULTS, "slippage_pct": 0.0025}\n',
         'DEFAULTS: dict = {**core.FLAT_DEFAULTS, "slippage_pct": 0.0025, "fill_moment": "open"}\nFILL_MOMENTS = ("open", "close")           # ── LIVE_FILL_20261229 ── the open of a minute = when the live engine trades; its close = runs from before\n'),
        ('_TIMES = tuple(k for k, v in DEFAULTS.items() if isinstance(v, str))\n',
         '_TIMES = tuple(k for k, v in DEFAULTS.items() if isinstance(v, str) and k != "fill_moment")\n'),
        ('    if override and not new & set(override) and set(DEFAULTS) - new <= set(override):\n',
         '    whole = bool(override) and set(DEFAULTS) - new - {"fill_moment"} <= set(override)\n    if whole and "fill_moment" not in override:\n        cfg["fill_moment"] = "close"                      # ── LIVE_FILL_20261229 ── a run from before the setting repeats as it was\n    if whole and not new & set(override):\n'),
        ('            cfg[k] = core.hm(m)\n    return cfg, (bad[0] if bad else _refuse(cfg))\n',
         '            cfg[k] = core.hm(m)\n    cfg["fill_moment"] = str(cfg["fill_moment"] or "").strip().lower()      # ── LIVE_FILL_20261229 ──\n    if cfg["fill_moment"] not in FILL_MOMENTS:\n        bad.append(f"fill_moment must be open (the moment live trades) or close (the minute\'s close, older runs) (got {cfg[\'fill_moment\']!r})")\n    return cfg, (bad[0] if bad else _refuse(cfg))\n'),
    ],
    'backend/app/backtest/snx/sphinx_data.py': [
        ('        """{strike: (close, volume)} of one side in one minute."""\n',
         '        """{strike: (close, volume, open)} of one side in one minute."""\n'),
        ('            return {float(k): (c, v or 0) for k, c, v in self.conn.execute(\n                f"SELECT k.strike, {_rupees(\'x.c\')}, x.volume FROM bt_c1m x JOIN bt_contracts k ON k.contract_id = x.contract_id WHERE x.grp_id=? AND x.ts=? ORDER BY x.rowid",\n',
         '            return {float(k): (c, v or 0, o) for k, c, v, o in self.conn.execute(\n                f"SELECT k.strike, {_rupees(\'x.c\')}, x.volume, {_rupees(\'x.o\')} FROM bt_c1m x JOIN bt_contracts k ON k.contract_id = x.contract_id WHERE x.grp_id=? AND x.ts=? ORDER BY x.rowid",\n'),
        ('        return {float(k): (c, v or 0) for k, c, v in self.conn.execute(\n            "SELECT strike, close, volume FROM backtest_candles_1m WHERE underlying=? AND expiry=? AND ts=? AND instrument_type=? ORDER BY rowid",\n',
         '        return {float(k): (c, v or 0, o) for k, c, v, o in self.conn.execute(\n            "SELECT strike, close, volume, open FROM backtest_candles_1m WHERE underlying=? AND expiry=? AND ts=? AND instrument_type=? ORDER BY rowid",\n'),
        ('        self._minute: Dict[Tuple[int, int], Dict[float, tuple]] = {}\n        self._day: Dict[Tuple[float, int], Option] = {}\n',
         '        self._minute: Dict[Tuple[int, int], Dict[float, tuple]] = {}\n        self._opens: Dict[Tuple[int, int], Dict[float, float]] = {}\n        self._day: Dict[Tuple[float, int], Option] = {}\n'),
        ('            self._minute[(side, m)] = {k: (float(c), float(v)) for k, (c, v) in self.file.minute_rows(self.expiry, side, self.date, m).items()\n                                       if c is not None and v > 0}\n',
         '            rows = self.file.minute_rows(self.expiry, side, self.date, m)\n            self._minute[(side, m)] = {k: (float(c), float(v)) for k, (c, v, _) in rows.items() if c is not None and v > 0}\n            self._opens[(side, m)] = {k: float(o) for k, (_, v, o) in rows.items() if o is not None and v > 0}\n'),
        ('        return q[0] if q else None\n\n',
         '        return q[0] if q else None\n\n    def open_px(self, strike: float, side: int, m: int) -> Optional[float]:\n        """── LIVE_FILL_20261229 ── the open of a minute the option traded in (sphinx_core.Price, for a sale at the start of a minute)."""\n        self.quote(side, m)\n        return self._opens[(side, m)].get(float(strike))\n\n'),
    ],
    'backend/app/backtest/snx/sphinx_sim.py': [
        ('Fills, as the study priced them (its CLOSE rule):\n  * a signal at the close of minute m buys at the close of the first minute m + 1 .. m + 5 the option traded in; none = no trade\n  * from the minute after the fill on: a minute that opens at or under the stop sells at that open, one whose low touches\n',
         'Fills. ── LIVE_FILL_20261229 ── moment "open" (the default of the settings) is when the live engine trades, "close" is the study\'s\nCLOSE rule (runs from before 29 Dec 2026), up to a minute later:\n  * a signal at the close of minute m buys at the open (close) of the first minute m + 1 .. m + 5 the option traded in; none = no\n    trade\n  * from the buying minute on, whose low and high come after its open ("close": from the minute after the buy): a minute that opens at or under the stop sells at that open, one whose low touches\n'),
        ('  * the timed sale at minute t: the close of the first minute t .. t + 15 the option traded in ("late" after t), else the\n    worked-out price at t ("modelled")\n',
         '  * the timed sale at minute t: the open (close) of the first minute t .. t + 15 the option traded in ("late" after t), else the\n    price worked out from the opens (closes) of minute t ("modelled"): nothing in it is later than the sale\n'),
        ('def walk(opt, opt2, ix: np.ndarray, ix2: Optional[np.ndarray], m: int, side: int, strike: float, rules: dict) -> Optional[dict]:\n',
         'def walk(opt, opt2, ix: np.ndarray, ix2: Optional[np.ndarray], m: int, side: int, strike: float, rules: dict,\n         moment: str = "close") -> Optional[dict]:\n'),
        ('    trade is sold (rules["stop"] and ["target"] are None then). -> raw prices, minutes, why; None = never traded after the signal."""\n    q1 = opt.option(strike, side)\n    fill = next((q for q in range(m + 1, min(NB, m + 1 + BUY_WAIT)) if q1.real[q]), None)\n',
         '    trade is sold (rules["stop"] and ["target"] are None then). -> raw prices, minutes, why; None = never traded after the signal.\n    moment: "open" or "close" of the minutes a buy and a timed sale are filled in."""\n    q1, live = opt.option(strike, side), moment == "open"\n    fill = next((q for q in range(m + 1, min(NB, m + 1 + BUY_WAIT)) if q1.real[q] and np.isfinite(q1.o[q])), None)\n'),
        ('    buy, out = float(q1.c[fill]), rules["out"]\n',
         '    buy, out = float((q1.o if live else q1.c)[fill]), rules["out"]\n'),
        ('        for q in range(fill + 1, out):\n',
         '        for q in range(fill if live else fill + 1, out):\n'),
        ('            return {**t, "m_out": q, "raw_out": float(q2.c[q]), "why": "time", "how": "late" if q > out else None}\n    return {**t, "m_out": out, "raw_out": core.worked_price(b.strikes, b.px, bx[:, 3], out, strike, side), "why": "time", "how": "modelled"}\n',
         '            return {**t, "m_out": q, "raw_out": float((q2.o if live else q2.c)[q]), "why": "time", "how": "late" if q > out else None}\n    return {**t, "m_out": out, "raw_out": core.worked_price(b.strikes, b.open_px if live else b.px, bx[:, 0 if live else 3], out, strike, side),\n            "why": "time", "how": "modelled"}\n'),
        ('    days, rules = src.sessions, core.leg_rules(cfg)\n',
         '    days, rules, moment = src.sessions, core.leg_rules(cfg), cfg.get("fill_moment", "close")\n    at = 0 if moment == "open" else 3                     # the index at the buy and at a timed sale; at a stop or target the minute\'s close\n'),
        ('            w = walk(opt, nxt, A[i], A[i + 1] if nxt is not None else None, m, side, k[0], R)\n',
         '            w = walk(opt, nxt, A[i], A[i + 1] if nxt is not None else None, m, side, k[0], R, moment)\n'),
        ('                           "idx_in": float(A[i][w["m_in"], 3]), "idx_out": float(A[j][w["m_out"], 3])})\n',
         '                           "idx_in": float(A[i][w["m_in"], at]), "idx_out": float(A[j][w["m_out"], at if w["why"] == "time" else 3])})\n'),
    ],
    'backend/app/backtest/snx/test_snx_runner.py': [
        ('# backend/app/backtest/snx/test_snx_runner.py — ── SNX_V1_20261228 ── TC-SPH-0030…0059, 0062…0067 (0057 on: ── SNX_WEEKEND_20261229 ──)\n',
         '# backend/app/backtest/snx/test_snx_runner.py — ── SNX_V1_20261228 ── TC-SPH-0030…0059, 0062…0067 (0057 on: ── SNX_WEEKEND_20261229 ──),\n# 0405…0409 (── LIVE_FILL_20261229 ── buys and timed sales at the live moment, and the older way)\n'),
        ('def study(folder, cfg_units=200, average=50):\n',
         'def study(folder, cfg_units=200, average=50, pr=0):\n    """pr: the price a buy and a timed sale get, 0 the open of the minute (── LIVE_FILL_20261229 ──), 3 its close as in the study."""\n'),
        ('    def worked(o, m, k, s):\n        ix, f = IX["S"][o["d"]][:, 3], None\n',
         '    def worked(o, m, k, s, at_=3):\n        ix, f = IX["S"][o["d"]][:, at_], None\n'),
        ('            v = [o["K"][i] + o["X"][i, 0, q, 3] - o["X"][i, 1, q, 3] for i in three if real(o, i, 0, q) and real(o, i, 1, q)]\n',
         '            v = [o["K"][i] + o["X"][i, 0, q, at_] - o["X"][i, 1, q, at_] for i in three if real(o, i, 0, q) and real(o, i, 1, q)]\n'),
        ('        return max(.05, .5 * o["X"][min(n)[1], s, m, 3]) if n else .05\n',
         '        return max(.05, .5 * o["X"][min(n)[1], s, m, at_]) if n else .05\n'),
        ('        k, buy, why, sale, sm = float(o["K"][i]), float(o["X"][i, s, fm, 3]), None, None, None\n',
         '        k, buy, why, sale, sm = float(o["K"][i]), float(o["X"][i, s, fm, pr]), None, None, None\n'),
        ('            for q in range(fm + 1, out):\n',
         '            for q in range(fm if pr == 0 else fm + 1, out):\n'),
        ('            sale, sm = (float(o2["X"][j, s, sm, 3]), sm) if sm is not None else (worked(o2, out, k, s), out)\n',
         '            sale, sm = (float(o2["X"][j, s, sm, pr]), sm) if sm is not None else (worked(o2, out, k, s, pr), out)\n'),
        ('SPOT = {}                                                                # the Sensex closes, by plain SQL\nfor ts, c in C["S"].execute("SELECT ts, close FROM backtest_candles_1m WHERE instrument_type=\'SPOT\' ORDER BY ts"):\n    SPOT[at(ts)] = c\n',
         'SPOT, OPENS = {}, {}                                                     # the Sensex closes and opens, by plain SQL\nfor ts, c, o_ in C["S"].execute("SELECT ts, close, open FROM backtest_candles_1m WHERE instrument_type=\'SPOT\' ORDER BY ts"):\n    SPOT[at(ts)], OPENS[at(ts)] = c, o_\n'),
        ('    return SPOT[(d, m)]\n\n',
         '    return SPOT[(d, m)]\n\n\ndef begins(d, m):\n    """The index at the start of a minute (a minute that never came: the last close)."""\n    return OPENS.get((d, m)) or spot(d, m)\n\n'),
        ('bad, repaired, worked_out = [], 0, 0\nfor t in T:\n    (d, bm), (d2, sm), m = at(t.entry_ts), at(t.exit_ts), sig_minute(t)\n    slip = 0.0025 / 100 * spot(d, m)\n    b = bar(t.tradingsymbol, t.entry_ts)\n    x = bar(t.tradingsymbol, t.exit_ts)\n    stop = {"morning": .88, "break": .75}.get(t.leg)\n    ok = b[4] > 0 and abs(t.entry_price - b[3] - slip) < .011 and 1 <= bm - m <= 5 and (t.sl is None) == (t.leg in core.NIGHTS) and (t.tp is None) == (t.leg != "morning")\n    ok = ok and (t.sl is None or abs(t.sl - b[3] * stop) < .011) and (t.tp is None or abs(t.tp - b[3] * 2) < .011)\n    if t.exit_reason == "SL":\n        ok = ok and abs(t.exit_price + slip - (x[0] if x[0] < b[3] * stop else b[3] * stop)) < .011 and x[4] > 0\n    elif t.exit_reason == "TP" and not t.ambiguous_fill:\n        ok = ok and abs(t.exit_price + slip - max(b[3] * 2, x[0])) < .011 and x[1] >= b[3] * 2 - .01\n    elif t.ambiguous_fill:\n        worked_out += 1\n        ok = ok and (x is None or x[4] == 0) and t.ambiguous\n    else:\n        ok = ok and abs(t.exit_price + slip - x[3]) < .011\n    gross = (t.exit_price - t.entry_price) * 200\n    pts = (spot(d2, sm) - spot(d, bm)) * (1 if t.instrument_type == "CE" else -1)\n    ok = (ok and t.direction == "BUY" and t.qty == 200 and abs(t.pnl - gross) < 2.1 and abs(t.charges - fees(t.entry_price, t.exit_price, 200)) < .021\n          and abs(t.net_pnl - (t.pnl - t.charges)) < .02 and abs(t.points - pts) < .021 and abs(t.entry_spot - spot(d, bm)) < .011 and t.hold_min == (t.exit_ts - t.entry_ts) // 60\n          and t.tradingsymbol.endswith(t.instrument_type) and t.expiry == FX.expiry("S", d))\n    if not ok:\n        bad.append((t.leg, t.tradingsymbol, str(d), bm, sm, t.exit_reason, t.entry_price, t.exit_price, b, x))\ncheck("TC-SPH-0031", f"each buy is the close of the first minute the option traded after its signal, each sale the stop, the target or the close of its minute, less 0.0025 % of the index each way; charges at 0.0325 % and the net again ({worked_out} sales worked out, marked so)",\n      not bad and worked_out == dg["exit_estimates"] == base["summary"]["ambiguous_fills"] > 0, bad[:3])\n\n',
         'def again_(T, pr):\n  """Every trade of a run from the price table. pr: 0 bought and sold on time at the open of the minute, 3 at its close. -> (wrong ones, worked out)"""\n  bad, worked_out, level = [], 0, begins if pr == 0 else spot\n  for t in T:\n      (d, bm), (d2, sm), m = at(t.entry_ts), at(t.exit_ts), sig_minute(t)\n      slip = 0.0025 / 100 * spot(d, m)\n      b = bar(t.tradingsymbol, t.entry_ts)\n      x = bar(t.tradingsymbol, t.exit_ts)\n      stop = {"morning": .88, "break": .75}.get(t.leg)\n      ok = b[4] > 0 and abs(t.entry_price - b[pr] - slip) < .011 and 1 <= bm - m <= 5 and (t.sl is None) == (t.leg in core.NIGHTS) and (t.tp is None) == (t.leg != "morning")\n      ok = ok and (t.sl is None or abs(t.sl - b[pr] * stop) < .011) and (t.tp is None or abs(t.tp - b[pr] * 2) < .011)\n      if t.exit_reason == "SL":\n          ok = ok and abs(t.exit_price + slip - (x[0] if x[0] < b[pr] * stop else b[pr] * stop)) < .011 and x[4] > 0\n      elif t.exit_reason == "TP" and not t.ambiguous_fill:\n          ok = ok and abs(t.exit_price + slip - max(b[pr] * 2, x[0])) < .011 and x[1] >= b[pr] * 2 - .01\n      elif t.ambiguous_fill:\n          worked_out += 1\n          ok = ok and (x is None or x[4] == 0) and t.ambiguous\n      else:\n          ok = ok and abs(t.exit_price + slip - x[pr]) < .011\n      gross = (t.exit_price - t.entry_price) * 200\n      out_ = level(d2, sm) if t.exit_reason in ("TIME", "NEXT_MORNING") else spot(d2, sm)\n      pts = (out_ - level(d, bm)) * (1 if t.instrument_type == "CE" else -1)\n      ok = (ok and t.direction == "BUY" and t.qty == 200 and abs(t.pnl - gross) < 2.1 and abs(t.charges - fees(t.entry_price, t.exit_price, 200)) < .021\n            and abs(t.net_pnl - (t.pnl - t.charges)) < .02 and abs(t.points - pts) < .021 and abs(t.entry_spot - level(d, bm)) < .011 and t.hold_min == (t.exit_ts - t.entry_ts) // 60\n            and t.tradingsymbol.endswith(t.instrument_type) and t.expiry == FX.expiry("S", d))\n      if not ok:\n          bad.append((t.leg, t.tradingsymbol, str(d), bm, sm, t.exit_reason, t.entry_price, t.exit_price, b, x))\n  return bad, worked_out\n\n\nbad, worked_out = again_(T, 0)\ncheck("TC-SPH-0031", f"each buy is the open of the first minute the option traded after its signal, each sale the stop, the target or the open of its minute, less 0.0025 % of the index each way; charges at 0.0325 % and the net again ({worked_out} sales worked out, marked so)",\n      not bad and worked_out == dg["exit_estimates"] == base["summary"]["ambiguous_fills"] > 0, bad[:3])\n\n\n# ── LIVE_FILL_20261229 ──\nlate_ = run(fill_moment="close")\nST_, T_ = study(BT, pr=3), late_["trades"]\nbad_, n_ = again_(T_, 3)\ncheck("TC-SPH-0405", f"the older way (the close of the same minutes): the {len(ST_)} trades of the study\'s own program one by one, and every price, charge and rupee again from the price table",\n      len(T_) == len(ST_) >= 30 and not apart(ST_, T_) and not bad_ and n_ == late_["summary"]["ambiguous_fills"] and [KEY(t) for t in T_] != [KEY(t) for t in T], (len(T_), len(ST_), apart(ST_, T_)[:2], bad_[:2]))\nin_buy = [t for t in T if t.entry_ts == t.exit_ts]\ntight_ = run(morning_stop_pct=1, break_stop_pct=1)\nin_buy += [t for t in tight_["trades"] if t.entry_ts == t.exit_ts]\nwaited = [t for t in T if at(t.entry_ts)[1] - sig_minute(t) > 1]\ncheck("TC-SPH-0406", f"with the live moment a stop touched in the buying minute sells in that minute, at the stop ({len(in_buy)} times with stops of 1% as well), never with the older way; {len(waited)} options that did not trade in the next minute are bought in the first one they did",\n      in_buy and all(t.exit_reason == "SL" and abs(t.exit_price + 0.0025 / 100 * spot(at(t.entry_ts)[0], sig_minute(t)) - t.sl) < .011 for t in in_buy) and not [t for t in T_ if t.entry_ts == t.exit_ts] and waited,\n      [(t.entry_price, t.sl, t.exit_price, t.exit_reason) for t in in_buy][:3])\nold_form = {k: v for k, v in RUN.DEFAULTS.items() if k != "fill_moment"}\nolder = {k: v for k, v in old_form.items() if not k.startswith("weekend_") and k != "yesterday_max"}\nread_as = [RUN.merge_cfg(o)[0]["fill_moment"] for o in (old_form, {**old_form, "lots": 3}, older, {**older, "fill_moment": "open"}, None, {}, {"lots": 3}, {"fill_moment": " Close "})]\nrep = run(**old_form)\ncheck("TC-SPH-0407", "a stored run or form from before the setting repeats with its own fill, the minute\'s close (also one from before the weekend trade, still without that trade); no settings or only a few have the live moment; another word is refused",\n      read_as == ["close"] * 3 + ["open"] * 4 + ["close"] and [vars(t) for t in rep["trades"]] == [vars(t) for t in T_] and RUN.merge_cfg(older)[0]["weekend_on"] is False\n      and RUN.merge_cfg({**older, "fill_moment": "open"})[0]["weekend_on"] is False and "fill_moment must be open" in RUN.merge_cfg({"fill_moment": "best"})[1], read_as)\n\n\n# one option by hand; its minute 40 has no candle, and what comes after a minute\'s open is wild\nclass Opt:\n    strikes = [49900.0, 50000.0, 50100.0]\n    symbol = "X"\n\n    def __init__(self, cells, wild=False):\n        self.a, self.wild = SD.Option([(m, *v) for m, v in cells.items()], "X"), wild\n\n    def option(self, k, s):\n        return self.a\n\n    def open_px(self, k, s, m):\n        return None if k == 48000.0 else max(0.0, (50000.0 - k) * (1 if s == 0 else -1)) + 100.0\n\n    def px(self, k, s, m):\n        return 9999.0 if self.wild and s == 0 else self.open_px(k, s, m)\n\n\nix_ = np.full((375, 4), 50000.0)\nwild_ix = ix_.copy()\nwild_ix[:, 1:] = 60000.0\ncells = {m: (100.0, 102.0, 99.0, 101.0, 500) for m in range(8, 35)}\nrules_ = {"stop": .12, "target": 1.0, "out": 40}\nwk_ = lambda c, moment="open", opt2=None, r=rules_: SIM.walk(Opt(c), opt2, ix_, wild_ix if opt2 else None, 10, 0, 48000.0, r, moment)      # noqa: E731\nboth_hit = wk_({**cells, 11: (100.0, 210.0, 80.0, 150.0, 500)})\ntp_hit = wk_({**cells, 11: (100.0, 210.0, 95.0, 150.0, 500)})\ncheck("TC-SPH-0408", "in the buying minute: stop and target both touched counts as the stop, the target alone sells at the target",\n      (both_hit["why"], both_hit["m_out"], both_hit["raw_out"]) == ("stop", 11, 88.0) and (tp_hit["why"], tp_hit["m_out"], tp_hit["raw_out"]) == ("target", 11, 200.0), (both_hit, tp_hit))\nnight = {"stop": None, "target": None, "out": 1}\nn1 = wk_(cells, opt2=Opt({3: (300.0, 310.0, 290.0, 305.0, 500)}, wild=True), r=night)\nn2 = wk_(cells, opt2=Opt({30: (300.0, 310.0, 290.0, 305.0, 500)}, wild=True), r=night)\nn3 = wk_(cells, "close", opt2=Opt({3: (300.0, 310.0, 290.0, 305.0, 500)}), r=night)\ncheck("TC-SPH-0409", "a night trade is sold at the open of the first minute it trades in the next session; one that does not trade is priced from the opens of its minute alone (its closes and the index after it are wild here)",\n      (n1["raw_out"], n1["m_out"], n1["how"]) == (300.0, 3, "late") and (n2["raw_out"], n2["m_out"], n2["how"]) == (2000.0, 1, "modelled") and n3["raw_out"] == 305.0, (n1, n2, n3))\n\n'),
        ('      and all(abs(t.entry_price - bar(t.tradingsymbol, t.entry_ts)[3]) < .006 for t in lots["trades"]))\n',
         '      and all(abs(t.entry_price - bar(t.tradingsymbol, t.entry_ts)[0]) < .006 for t in lots["trades"]))\n'),
        ('      all(said[k] == w for k, (_, w) in wrong_set.items()) and RUN.merge_cfg(None) == ({**core.FLAT_DEFAULTS, "slippage_pct": 0.0025}, "")\n',
         '      all(said[k] == w for k, (_, w) in wrong_set.items()) and RUN.merge_cfg(None) == ({**core.FLAT_DEFAULTS, "slippage_pct": 0.0025, "fill_moment": "open"}, "")\n'),
    ],
    'backend/app/engine/bb_v3/beacon_live.py': [
        ('actions are done at once. The backtest prices the same action at the CLOSE of minute m + 1 (its\n"live" fill mode at the open of m + 1, the price this engine meets):\n',
         'actions are done at once. The backtest prices the same action at the OPEN of minute m + 1, the\nprice this engine meets (LIVE_FILL_20261229; its older way, still a setting there, at the close of m + 1):\n'),
    ],
    'backend/app/engine/bb_v3/beacon_manager.py': [
        ('# Against the backtest: (1) the paper fill is the price of the moment (the backtest pays the next minute\'s close + Rs 2; its "live"\n# mode the next minute\'s open), a real buy is a limit order at the best offer (_buy_kw); (2) the stop sells at the first price seen\n',
         "# Against the backtest: (1) the paper fill is the price of the moment (the backtest pays the next minute's open + Rs 2,\n# LIVE_FILL_20261229), a real buy is a limit order at the best offer (_buy_kw); (2) the stop sells at the first price seen\n"),
    ],
    'backend/app/engine/bb_v3/test_beacon_engine.py': [
        ("    # ── 1. no stops: every price the backtest's live fill (a weekend call: same days and strike) ──\n",
         "    # ── 1. no stops: every price the backtest's live fill ──\n"),
        ('    for t, r in zip(want, got):\n        if t["leg"] == "weekend":\n            continue\n',
         '    for t, r in zip(want, got):                             # ── LIVE_FILL_20261229 ── the weekend call too: the backtest takes opens there now\n'),
        ('    check("TC-BB3-0081", "each call and put was bought and sold at the backtest\'s price of the moment (the minute\'s open)",\n',
         '    check("TC-BB3-0081", "each call, put and weekend call was bought and sold at the backtest\'s price of the moment (the minute\'s open)",\n'),
    ],
    'backend/app/engine/bb_v3/test_beacon_live.py': [
        ('    a buy at the open of the minute that starts, a sell at the open of the first traded minute from it, a stop at\n    the stop (at the open when the minute opened through it), the weekend call at the closes the backtest uses.\n',
         '    a buy at the open of the minute that starts (── LIVE_FILL_20261229 ── the weekend call too), a sell at the open of the first\n    traded minute from it, a stop at the stop, from the buying minute on (at the open when a later minute opened through it).\n'),
        ('                    if m == pos["m_in"]:\n                        if c[3] < pos["raw_in"]:\n                            close(m, stop, "stop")\n                    else:\n',
         '                    if m == pos["m_in"]:\n                        close(m, stop, "stop")\n                    else:\n'),
        ('                    if a["why"] == "weekend":\n                        b, _ = sim.exit_px(ch, days[i]["c"], pos["K"], "CE", m + 1)\n                        close(m + 1, b, "time")\n                    else:\n                        b, _ = sim._open_exit(ch, days[i]["c"], pos["K"], pos["side"], m + 1)\n                        close(m + 1, b, "slow" if a["why"] == "slow" else "time")\n',
         '                    b, _ = sim._open_exit(ch, days[i]["o"], pos["K"], pos["side"], m + 1)\n                    close(m + 1, b, "slow" if a["why"] == "slow" else "time")\n'),
        ('                    if a["leg"] == "weekend":\n                        px = ch.px(K, "CE", mi)\n                        if px is None or nxt is None or not sim.Chain(nxt).has(K, "CE"):\n                            continue\n                    else:\n                        c = ch.cell(K, a["side"], mi)\n                        if c is None or not (c[4] or 0) > 0 or c[0] is None:\n                            continue\n                        px = float(c[0])\n',
         '                    c = ch.cell(K, a["side"], mi)\n                    if c is None or not (c[4] or 0) > 0 or c[0] is None:\n                        continue\n                    px = float(c[0])\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_live.py': [
        ('Timing against the backtest (its CLOSE rule buys at the close of minute m + 1): the engine buys at the price of the moment a\n',
         "Timing against the backtest (it buys at the open of minute m + 1, LIVE_FILL_20261229; its older way at that minute's close): the engine buys at the price of the moment a\n"),
    ],
    'backend/app/engine/snx_v1/sphinx_manager.py': [
        ("# Against the backtest: the paper fill is the price of the moment (the backtest pays the next minute's close and a small\n",
         "# Against the backtest: the paper fill is the price of the moment (the backtest pays the next minute's open, LIVE_FILL_20261229, and a small\n"),
    ],
    'backend/app/trust/test_trust_plain.py': [
        ('      sl["cls"] == "TRIGGER" and all(x["c"] is None and "NO_REF" in x["flags"] for x in bb), (sl, bb))\ncheck("TC-TRUST-0123", "one lot is 20 units for Sphinx and 30 for Beacon",\n',
         '      sl["cls"] == "TRIGGER" and all(x["c"] is None and "NO_REF" in x["flags"] for x in bb), (sl, bb))\n# ── LIVE_FILL_20261229 ── the backtest of the two buys and sells on time at the open of the minute\napart = {s: {d: {t: (o, 9000.0, 1.0, 5000.0) for t, (o, _h, _l, _c) in m.items()} for d, m in v.items()} for s, v in prices.items()}\nF2 = TC.compute(legs, [], {}, [], {}, str(REC), {}, prices=apart)["fills"]\ncheck("TC-TRUST-0129", "the backtest\'s price is the open of its minute: a high, low or close far away changes no comparison",\n      len(F2) == len(F) and [x["c"] for x in F2] == [x["c"] for x in F] and sum(x["c"] is not None for x in F) >= 4, [(x["c"], y["c"]) for x, y in zip(F, F2)])\ncheck("TC-TRUST-0123", "one lot is 20 units for Sphinx and 30 for Beacon",\n'),
    ],
    'backend/app/trust/trust_core.py': [
        ('#   BB_V3, SNX_V1  (── SLIP_REPORT_20261229 ──) entry .......... close of the minute after the signal minute\n#           planned sales ..................................... close of the minute of the sale (Sphinx: of its fixed minute)\n',
         '#   BB_V3, SNX_V1  (── SLIP_REPORT_20261229 ──) entry .......... open of the minute after the signal minute\n#           planned sales ..................................... open of the minute of the sale (Sphinx: of its fixed minute)\n#           (── LIVE_FILL_20261229 ── as their backtests fill now; until then the close of those minutes)\n'),
        ('    """── SLIP_REPORT_20261229 ── Close of the first minute from t on in which the option traded, `wait` minutes looked at."""\n',
         '    """── SLIP_REPORT_20261229 ── Open (── LIVE_FILL_20261229 ──) of the first minute from t on in which the option traded, `wait`\n    minutes looked at."""\n'),
        ('            return day[ts + 60 * q][3], "EXACT" if q == 0 else "LATER"\n',
         '            return day[ts + 60 * q][0], "EXACT" if q == 0 else "LATER"\n'),
        ('    if fam in LOTS:                                        # ── SLIP_REPORT_20261229 ── (build_fills looks for the next traded minute)\n        return ("C", 0)\n    if fam == "TSG":                                       # ── TRUST_TSG2_20261218 ──\n',
         '    if fam in LOTS:                                        # ── SLIP_REPORT_20261229 ── (build_fills looks for the next traded minute)\n        return ("O", 0)                                    # ── LIVE_FILL_20261229 ── the moment their backtests fill\n    if fam == "TSG":                                       # ── TRUST_TSG2_20261218 ──\n'),
    ],
    'backend/app/trust/trust_live.py': [
        ('    """── SLIP_REPORT_20261229 ── The minutes the backtest prices this trade at: it buys at the close of the minute after the signal\n',
         '    """── SLIP_REPORT_20261229 ── The minutes the backtest prices this trade at: it buys at the open of the minute after the signal\n'),
    ],
    'frontend/src/pages/backtest/BeaconBacktest.jsx': [
        ('const LS_KEY = "scalp_backtest_bb_v3";\nexport function loadBb3Form() {\n  try { return { ...BB3_DEFAULTS, ...(JSON.parse(localStorage.getItem(LS_KEY)) || {}) }; } catch { return { ...BB3_DEFAULTS }; }\n',
         'const LS_KEY = "scalp_backtest_bb_v3";\n// ── LIVE_FILL_20261229 ── A form saved before the fill setting: untouched it takes today\'s default; with settings of its own it keeps\n// the fill it was run with (the minute\'s close), and the form shows that.\nconst saved = () => {\n  const f = JSON.parse(localStorage.getItem(LS_KEY)) || {};\n  if (f.fill_moment === undefined && Object.keys(f).some((k) => k in BB3_DEFAULTS && String(f[k] ?? "") !== String(BB3_DEFAULTS[k]))) f.fill_moment = "close";\n  return f;\n};\nexport function loadBb3Form() {\n  try { return { ...BB3_DEFAULTS, ...saved() }; } catch { return { ...BB3_DEFAULTS }; }\n'),
    ],
    'frontend/src/pages/backtest/RunComparison.jsx': [
        ('import { bb3ParamSummary, isBb3Config } from "./beaconConfig";   // ── BB3_BACKTEST_20261226 ──\n',
         'import { bb3ParamSummary, bb3Stored, isBb3Config } from "./beaconConfig";   // ── BB3_BACKTEST_20261226 ──\n'),
        ('const forDiff = (runs) => runs.map((r) => ({ id: r.run_id, group: r.strategy_id, config: isSnxConfig(r.config) ? snxStored(r.config) : r.config }));   // ── SNX_WEEKEND_20261229 ── a Sphinx run from before the weekend trade ran without it: "off", not "not set"\n',
         'const forDiff = (runs) => runs.map((r) => ({ id: r.run_id, group: r.strategy_id, config: isSnxConfig(r.config) ? snxStored(r.config) : isBb3Config(r.config) ? bb3Stored(r.config) /* ── LIVE_FILL_20261229 ── */ : r.config }));   // ── SNX_WEEKEND_20261229 ── a Sphinx run from before the weekend trade ran without it: "off", not "not set"\n'),
    ],
    'frontend/src/pages/backtest/SphinxBacktest.jsx': [
        ('const LS_KEY = "scalp_backtest_snx_v2";   // ── SNX_WEEKEND_20261229 ── a new name: everybody starts from the new rules\nexport function loadSnxForm() {\n  try { return { ...SNX_DEFAULTS, ...(JSON.parse(localStorage.getItem(LS_KEY)) || {}) }; } catch { return { ...SNX_DEFAULTS }; }\n',
         'const LS_KEY = "scalp_backtest_snx_v2";   // ── SNX_WEEKEND_20261229 ── a new name: everybody starts from the new rules\n// ── LIVE_FILL_20261229 ── A form saved before the fill setting: untouched it takes today\'s default; with settings of its own it keeps\n// the fill it was run with (the minute\'s close), and the form shows that.\nconst saved = () => {\n  const f = JSON.parse(localStorage.getItem(LS_KEY)) || {};\n  if (f.fill_moment === undefined && Object.keys(f).some((k) => k in SNX_DEFAULTS && String(f[k] ?? "") !== String(SNX_DEFAULTS[k]))) f.fill_moment = "close";\n  return f;\n};\nexport function loadSnxForm() {\n  try { return { ...SNX_DEFAULTS, ...saved() }; } catch { return { ...SNX_DEFAULTS }; }\n'),
        ('      <select style={{ ...inputStyle, width: "100%" }} value={v ? "1" : ""} title={f.t} onChange={(e) => set(f.k, !!e.target.value)}>\n',
         '      <select style={{ ...inputStyle, width: "100%" }} value={f.bool ? (v ? "1" : "") : v} title={f.t}\n        onChange={(e) => set(f.k, f.bool ? !!e.target.value : e.target.value)}>\n'),
    ],
    'frontend/src/pages/backtest/beaconConfig.js': [
        ('  slippage_rs: 2,\n',
         '  slippage_rs: 2, fill_moment: "open",   // ── LIVE_FILL_20261229 ──\n'),
        ('    F("eod_square_off", "Square-off", "sq", "15:15, 15:20", "HH:MM. Calls and puts close here.", { time: 1 }),\n    F("slippage_rs", "Slippage ₹ per fill", "slip", "0.5, 1, 2", "Taken off the buy and the sell of every trade.", { step: 0.25 }),\n',
         '    F("eod_square_off", "Square-off", "sq", "15:15, 15:20", "HH:MM. Calls and puts close here.", { time: 1 }),\n    F("fill_moment", "Buys and timed sales at", "fill", "open, close", "Which price a buy or a timed sale gets. Live trades within seconds of the signal: that is the open of the next minute. Until 29 December 2026 the backtest took that minute\'s close.", { o: [["open", "Next open (as live)"], ["close", "Next close (older)"]] }),   // ── LIVE_FILL_20261229 ──\n    F("slippage_rs", "Slippage ₹ per fill", "slip", "0.5, 1, 2", "Taken off the buy and the sell of every trade.", { step: 0.25 }),\n'),
        ('\nconst legOn = (c, p) => (c[`${p}_on`] ? "on" : "off");\nexport function bb3Sentence(c) {\n',
         '\n// ── LIVE_FILL_20261229 ── A stored config as it ran: one from before the setting was filled at the minute\'s close.\nexport const bb3Stored = (c) => ({ ...c, fill_moment: c.fill_moment ?? "close" });\n\n// ── LIVE_FILL_20261229 ── the fill in words\nconst fillWords = (c) => (c.fill_moment === "close"\n  ? "Buys and timed sales get the close of the minute after the signal, as in runs before 29 December 2026; live trades up to a minute earlier."\n  : "Buys and timed sales get the open of the minute after the signal, the moment live trades.");\nconst fillChip = (c) => ["Buys and timed sales", c.fill_moment === "close" ? "next minute\'s close (older runs)" : "next minute\'s open (as live)"];\n\nconst legOn = (c, p) => (c[`${p}_on`] ? "on" : "off");\nexport function bb3Sentence(cfg) {\n  const c = bb3Stored(cfg);\n'),
        ('  return `${calls} ${puts}${watch}${wk} One trade at a time; calls and puts close by ${c.eod_square_off}.`;\n',
         '  return `${calls} ${puts}${watch}${wk} One trade at a time; calls and puts close by ${c.eod_square_off}. ${fillWords(c)}`;\n'),
        ('export function bb3Describe(c) {\n  const out = [["Legs", `calls ${legOn(c, "call")} · puts ${legOn(c, "put")} · weekend ${legOn(c, "weekend")}`]];\n',
         'export function bb3Describe(cfg) {\n  const c = bb3Stored(cfg), out = [["Legs", `calls ${legOn(c, "call")} · puts ${legOn(c, "put")} · weekend ${legOn(c, "weekend")}`]];\n'),
        ('    if (/_on$/.test(f.k) || f.k === "lots" || f.k === "slippage_rs" || (f.show && !f.show(c))) continue;\n',
         '    if (/_on$/.test(f.k) || f.k === "lots" || f.k === "slippage_rs" || f.k === "fill_moment" || (f.show && !f.show(c))) continue;\n'),
        ('  out.push(["Slippage", `${fmtMoney(c.slippage_rs, { sign: false, dp: 2 })} per fill`], ["Lots", String(c.lots)]);\n',
         '  out.push(fillChip(c), ["Slippage", `${fmtMoney(c.slippage_rs, { sign: false, dp: 2 })} per fill`], ["Lots", String(c.lots)]);\n'),
        ('export function bb3ParamSummary(c) {\n  if (!c) return "—";\n  const p = [];\n',
         'export function bb3ParamSummary(cfg) {\n  if (!cfg) return "—";\n  const c = bb3Stored(cfg), p = [];\n'),
        ('    if (f.noSweep || (f.show && !f.show(c)) || String(c[f.k] ?? "") === String(BB3_DEFAULTS[f.k])) continue;\n',
         '    if (f.noSweep || f.k === "fill_moment" || (f.show && !f.show(c)) || String(c[f.k] ?? "") === String(BB3_DEFAULTS[f.k])) continue;\n'),
        ('  return p.length ? p.join(" · ") : "L (study defaults)";\n',
         '  return (p.length ? p.join(" · ") : "L (study defaults)") + (c.fill_moment === "close" ? " · fill close" : "");\n'),
        ('    if (f.bool) return /^(on|off)$/i.test(t) ? { v: /^on$/i.test(t) } : { err: `"${t}" must be on or off` };\n    if (f.time) return /^\\d{1,2}:\\d{2}$/.test(t) ? { v: t } : { err: `"${t}" must be HH:MM` };\n',
         '    if (f.bool) return /^(on|off)$/i.test(t) ? { v: /^on$/i.test(t) } : { err: `"${t}" must be on or off` };\n    if (f.o) return f.o.some(([id]) => id === t.toLowerCase()) ? { v: t.toLowerCase() } : { err: `"${t}" must be ${f.o.map(([id]) => id).join(" or ")}` };   // ── LIVE_FILL_20261229 ──\n    if (f.time) return /^\\d{1,2}:\\d{2}$/.test(t) ? { v: t } : { err: `"${t}" must be HH:MM` };\n'),
    ],
    'frontend/src/pages/backtest/sphinxConfig.js': [
        ('  slippage_pct: 0.0025,\n',
         '  slippage_pct: 0.0025, fill_moment: "open",   // ── LIVE_FILL_20261229 ──\n'),
        ('      { step: 0.1, zeroOff: 1, show: (f) => !!f.morning_on || !!f.break_on }),   // ── SNX_WEEKEND_20261229 ──\n    F("slippage_pct", "Slippage (% of Sensex) per fill", "slip", "0.00125, 0.0025, 0.005", "Taken off the buy and the sell of every trade. 0.0025% of 80,000 is ₹2.", { step: 0.0005 }),\n',
         '      { step: 0.1, zeroOff: 1, show: (f) => !!f.morning_on || !!f.break_on }),   // ── SNX_WEEKEND_20261229 ──\n    F("fill_moment", "Buys and timed sales at", "fill", "open, close", "Which price a buy or a timed sale gets. Live trades within seconds of the signal: that is the open of the next minute. Until 29 December 2026 the backtest took that minute\'s close.", { o: [["open", "Next open (as live)"], ["close", "Next close (older)"]] }),   // ── LIVE_FILL_20261229 ──\n    F("slippage_pct", "Slippage (% of Sensex) per fill", "slip", "0.00125, 0.0025, 0.005", "Taken off the buy and the sell of every trade. 0.0025% of 80,000 is ₹2.", { step: 0.0005 }),\n'),
        ('export const snxStored = (c) => ({ ...c, weekend_on: c.weekend_on ?? false, yesterday_max: c.yesterday_max ?? 0 });\n',
         '// ── LIVE_FILL_20261229 ── and one from before that setting was filled at the minute\'s close\nexport const snxStored = (c) => ({ ...c, weekend_on: c.weekend_on ?? false, yesterday_max: c.yesterday_max ?? 0, fill_moment: c.fill_moment ?? "close" });\n\n// ── LIVE_FILL_20261229 ── the fill in words\nconst fillWords = (c) => (c.fill_moment === "close"\n  ? "Buys and timed sales get the close of the minute after the signal, as in runs before 29 December 2026; live trades up to a minute earlier."\n  : "Buys and timed sales get the open of the minute after the signal, the moment live trades.");\nconst fillChip = (c) => ["Buys and timed sales", c.fill_moment === "close" ? "next minute\'s close (older runs)" : "next minute\'s open (as live)"];\n'),
        ('  return `${wkd} ${eve} ${mor} ${brk}${yday} One trade at a time.`;\n',
         '  return `${wkd} ${eve} ${mor} ${brk}${yday} One trade at a time. ${fillWords(c)}`;\n'),
        ('    if (["weekend_on", "evening_on", "morning_on", "break_on", "lots", "slippage_pct"].includes(f.k) || (f.show && !f.show(c))) continue;\n',
         '    if (["weekend_on", "evening_on", "morning_on", "break_on", "lots", "slippage_pct", "fill_moment"].includes(f.k) || (f.show && !f.show(c))) continue;\n'),
        ('  out.push(["Slippage", `${fmtPct(c.slippage_pct, { dp: 4 })} of Sensex per fill`], ["Lots", String(c.lots)]);\n',
         '  out.push(fillChip(c), ["Slippage", `${fmtPct(c.slippage_pct, { dp: 4 })} of Sensex per fill`], ["Lots", String(c.lots)]);\n'),
        ('    if (f.noSweep || (f.show && !f.show(c)) || String(c[f.k] ?? "") === String(SNX_DEFAULTS[f.k])) continue;\n',
         '    if (f.noSweep || f.k === "fill_moment" || (f.show && !f.show(c)) || String(c[f.k] ?? "") === String(SNX_DEFAULTS[f.k])) continue;\n'),
        ('  return p.length ? p.join(" · ") : "Edition 1 (study defaults)";\n',
         '  return (p.length ? p.join(" · ") : "Edition 1 (study defaults)") + (c.fill_moment === "close" ? " · fill close" : "");\n'),
        ('    if (f.bool) return /^(on|off)$/i.test(t) ? { v: /^on$/i.test(t) } : { err: `"${t}" must be on or off` };\n    if (f.time) return /^\\d{1,2}:\\d{2}$/.test(t) ? { v: t } : { err: `"${t}" must be HH:MM` };\n',
         '    if (f.bool) return /^(on|off)$/i.test(t) ? { v: /^on$/i.test(t) } : { err: `"${t}" must be on or off` };\n    if (f.o) return f.o.some(([id]) => id === t.toLowerCase()) ? { v: t.toLowerCase() } : { err: `"${t}" must be ${f.o.map(([id]) => id).join(" or ")}` };   // ── LIVE_FILL_20261229 ──\n    if (f.time) return /^\\d{1,2}:\\d{2}$/.test(t) ? { v: t } : { err: `"${t}" must be HH:MM` };\n'),
    ],
    'frontend/uitest/test_ui_bb3.py': [
        ('def open_page(b, w, h, theme, level="admin"):\n',
         'def open_page(b, w, h, theme, level="admin", stored=None):\n'),
        ('    pg.add_init_script(f"localStorage.setItem(\'scalp.theme\', \'{theme}\');")\n    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level=level)))\n',
         '    pg.add_init_script(f"localStorage.setItem(\'scalp.theme\', \'{theme}\');")\n    if stored:                                                         # ── LIVE_FILL_20261229 ── what this browser kept from before\n        pg.add_init_script(f"localStorage.setItem({json.dumps(stored[0])}, {json.dumps(json.dumps(stored[1]))});")\n    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level=level)))\n'),
        ('        run_now(pg)\n        pg.get_by_role("button", name="Compare Runs", exact=True).click()\n',
         '        run_now(pg)\n        # ── LIVE_FILL_20261229 ── a run stored before the fill setting: the first run again, without it\n        runs = api("/api/backtest/runs")\n        c0 = runs["runs"][-1]["config"]\n        c1 = {k: v for k, v in (json.loads(c0) if isinstance(c0, str) else c0).items() if k != "fill_moment"}\n        runs["runs"].append(dict(runs["runs"][-1], run_id="before-the-fill-setting", config=json.dumps(c1) if isinstance(c0, str) else c1))\n        pg.route(re.compile(r"/api/backtest/runs(\\?.*)?$"), lambda r: r.fulfill(json=runs))\n        pg.get_by_role("button", name="Compare Runs", exact=True).click()\n'),
        ('        check("TC-BB3-0056", "L (study defaults)" in text and "cRSI 75" in text and "BB3" in text, "Compare Runs names the study\'s L, and the other run by what differs", text[:700])\n        shot(pg, "bb3-compare")\n        check("TC-BB3-0056", pg.errors == [], "no script errors there", pg.errors)\n        pg.context.close()\n',
         '        check("TC-BB3-0056", "L (study defaults)" in text and "cRSI 75" in text and "BB3" in text, "Compare Runs names the study\'s L, and the other run by what differs", text[:700])\n        check("TC-BB3-0180", cfg["fill_moment"] == "open" and "L (study defaults) · fill close" in text, "a run stores its fill; a run stored before the setting says \'fill close\'", text[:1200])\n        shot(pg, "bb3-compare")\n        check("TC-BB3-0056", pg.errors == [], "no script errors there", pg.errors)\n        pg.context.close()\n\n        print("The fill moment")                                           # ── LIVE_FILL_20261229 ──\n        pg = open_page(b, 1440, 900, "dark", stored=("scalp_backtest_bb_v3", {"call_rsi": 72}))\n        sel = field(pg, "Option and size", "Buys and timed sales at")\n        check("TC-BB3-0179", sel.input_value() == "close" and "get the close of the minute after the signal" in said(pg), "a form with settings of its own, kept from before the setting, stays on the minute\'s close and says so", said(pg)[-300:])\n        sel.select_option(label="Next open (as live)")\n        check("TC-BB3-0179", "get the open of the minute after the signal, the moment live trades" in said(pg), "one choice brings the live moment", said(pg)[-300:])\n        pg.context.close()\n        pg = open_page(b, 1440, 900, "dark", stored=("scalp_backtest_bb_v3", {"lots": 10}))\n        check("TC-BB3-0179", field(pg, "Option and size", "Buys and timed sales at").input_value() == "open", "an untouched form kept from before opens on the live moment")\n        pg.context.close()\n'),
    ],
    'frontend/uitest/test_ui_snx.py': [
        ('        new = ("weekend_on", "weekend_cap_pct", "weekend_sell", "weekend_ema", "weekend_gap_days", "yesterday_max")\n',
         '        new = ("weekend_on", "weekend_cap_pct", "weekend_sell", "weekend_ema", "weekend_gap_days", "yesterday_max", "fill_moment")\n'),
        ('        text = pg.locator("body").inner_text()\n        check("TC-SPHUI-0066", "Edition 1 (study defaults)" in text and "bGauge 1.5" in text and "SNX" in text, "Compare Runs names the study\'s rules, and the other run by what differs", text[:900])\n',
         '        text = pg.locator("body").inner_text()\n        check("TC-SPHUI-0101", cfg["fill_moment"] == "open" and "yday off · fill close" in text, "a run stores its fill; a run stored before the setting says \'fill close\'", text[:1200])\n        check("TC-SPHUI-0066", "Edition 1 (study defaults)" in text and "bGauge 1.5" in text and "SNX" in text, "Compare Runs names the study\'s rules, and the other run by what differs", text[:900])\n'),
        ('              "is left alone: the page opens on the rules of today", said(pg))\n        pg.context.close()\n',
         '              "is left alone: the page opens on the rules of today", said(pg))\n        pg.context.close()\n\n        print("The fill moment")                                           # ── LIVE_FILL_20261229 ──\n        pg = open_page(b, 1440, 900, "dark", stored=("scalp_backtest_snx_v2", {"morning_stop_pct": 15}))\n        sel = field(pg, "Option, size and limits", "Buys and timed sales at")\n        check("TC-SPHUI-0100", sel.input_value() == "close" and "get the close of the minute after the signal" in said(pg), "a form with settings of its own, kept from before the setting, stays on the minute\'s close and says so", said(pg)[-300:])\n        sel.select_option(label="Next open (as live)")\n        check("TC-SPHUI-0100", "get the open of the minute after the signal, the moment live trades" in said(pg), "one choice brings the live moment", said(pg)[-300:])\n        pg.context.close()\n        pg = open_page(b, 1440, 900, "dark", stored=("scalp_backtest_snx_v2", {"lots": 10}))\n        check("TC-SPHUI-0100", field(pg, "Option, size and limits", "Buys and timed sales at").input_value() == "open", "an untouched form kept from before opens on the live moment")\n        pg.context.close()\n'),
    ],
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
done = []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    repo_map()
try:
    for p, cur, new in plan:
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
print(f"ok {FENCE} applied: the backtests of Beacon and Sphinx fill at the live moment. Commit the changed files and this script.")
