#!/usr/bin/env python3
# apply_thin_history.py — fence THIN_HISTORY_20261229 (TD-422, DEF-409)
# 29 Dec 2026. Sphinx reads today's option chains against the 20 sessions before. On the server, whose recorder keeps only a few NIFTY
# strikes, 23 good NIFTY days were overwritten by days worked out of those few (8 contracts of 42), and the gauge of the range break moved
# by up to 0.45. Now a stored day is not kept, takes no live day's place, and goes when an older version had kept it, if it holds under 75 % of
# the strikes the rules read, or has fewer than 338 minutes with option candles (it stops at noon, or has a hole). A stored day without open
# interest does not take the place of a live day that has it. No real day since 1 Aug 2023 is refused (the leanest: 85 %, 350 minutes), and a
# normal backtest gives the same trades. The rules' number goes from 1 to 2: every kept day is read again once (the first backtest takes a few minutes).
# The [SNX][HISTORY] line of the log says how many days hold too little; one alert a day says when the range break is judged without an index.
# WHERE SPHINX TRADES ON A THIN STORE (the server): install this AND run restore_lines.py in one go, before 08:00 of a trading day. At 08:00 the
# thin days are taken out; without the good ones back, NIFTY has no part in the range break until 8 new days are kept, which is worse than before.
# Run: python3 apply_thin_history.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'THIN_HISTORY_20261229'
PARENTS = {'backend/app/engine/snx_v1/sphinx_lines.py': 'SNX_V1_20261228', 'backend/app/engine/snx_v1/sphinx_engine.py': 'SNX_LIVE_SAFE_20261228', 'backend/app/backtest/snx/test_snx_runner.py': 'LIVE_FILL_20261229', 'backend/app/event_bus/alert_words.py': 'SNX_V1_20261228'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_thin_history.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/backtest/snx/test_snx_runner.py', 'backend/app/engine/snx_v1/test_sphinx_core.py', 'backend/app/engine/snx_v1/test_sphinx_engine.py', 'backend/app/engine/snx_v1/test_sphinx_live.py', 'backend/app/engine/test_fleet_adversarial.py', 'backend/app/engine/test_fleet_live.py', 'backend/app/engine/test_safety_layers.py', 'backend/app/event_bus/test_alert_words.py']
EDITS = {
    'backend/app/backtest/snx/fixture_snx.py': [
        ('SIDE_STRIKES = {"S": 10, "N": 6, "B": 5}           # stored each side of the money, minute by minute (as Dhan has them)\n',
         'SIDE_STRIKES = {"S": 10, "N": 10, "B": 10}         # stored each side of the money, minute by minute (as Dhan has them; ── THIN_HISTORY_20261229 ── all three)\n'),
        ('def market(folder, seed=3, recorder_plain=True):\n',
         'def market(folder, seed=1, recorder_plain=True):\n'),
    ],
    'backend/app/backtest/snx/test_snx_runner.py': [
        ('# 0405…0409 (── LIVE_FILL_20261229 ── buys and timed sales at the live moment, and the older way)\n',
         '# 0405…0409 (── LIVE_FILL_20261229 ── buys and timed sales at the live moment, and the older way), 0410…0414, 0416, 0417 (── THIN_HISTORY_20261229 ──)\n'),
        ('hs.close(), shutil.rmtree(half)\n',
         'hs.close(), shutil.rmtree(half)\n\n# ── THIN_HISTORY_20261229 ── (TD-422, DEF-409) a store that holds too little of the option chain\nfew = TMP / "few"\nshutil.copytree(BT, few)\nfdb, few_day, late_day, no_oi = str(few / "backtest.db"), DAYS[-3], DAYS[-4], DAYS[-2]      # NIFTY options of these days are only in the recorder\nsc = SD.open_stores(DB)\nsc.load(DAYS[0], DAYS[-1])\natm = 50 * round(float(sc.index_day("N", few_day)[0, 3]) / 50)\nwc = sqlite3.connect(few / "recorder" / "NIFTY.db")\nOF = "instrument_type IN (\'CE\',\'PE\') AND ts>=? AND ts<?"\non_day = lambda d, a=0, b=375: (FX.t915(d) + a * 60, FX.t915(d) + b * 60)      # noqa: E731\nwc.execute(f"DELETE FROM backtest_candles_1m WHERE {OF} AND strike NOT IN (?,?,?,?)", (*on_day(few_day), atm - 50, atm, atm + 50, atm + 100))      # 8 contracts, as the server had them\nwc.execute(f"DELETE FROM backtest_candles_1m WHERE {OF}", on_day(late_day, 0, 120))                      # the recorder was started at 11:15\nwc.execute(f"UPDATE backtest_candles_1m SET oi=0, volume=0 WHERE {OF}", on_day(no_oi))                   # as the recorder wrote them in September 2026\nleft_ = wc.execute(f"SELECT COUNT(*) FROM backtest_candles_1m WHERE {OF}", on_day(few_day)).fetchone()[0]\nwc.commit(), wc.close()\nwc = sqlite3.connect(few / "corpus" / "BANKNIFTY.db")\nwc.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND (rowid % 5)=0 AND grp_id IN (SELECT grp_id FROM bt_groups WHERE instrument_type<>\'SPOT\')", on_day(few_day))\nwc.commit(), wc.close()\n(few / SL.FILE_NAME).unlink()\nfs = SL.LinesStore(few / SL.FILE_NAME)\nseen_live = {k: np.full(375, 0.25) for k in "cghp"}\nkept_as = lambda ix, d: (fs.get(ix, d) or {}).get("src")                                             # noqa: E731\nis_live = lambda: kept_as("N", few_day) == "live" and all(np.array_equal(fs.get("N", few_day)[k], seen_live[k]) for k in "cghp")      # noqa: E731\nfs.put("N", few_day, seen_live, expiry="x", src="live")\nf1 = SL.ensure_history(fs, fdb, DAYS[-1], sessions=10)\nf2 = SL.ensure_history(fs, fdb, DAYS[-1], sessions=10)\ncheck("TC-SPH-0410", "a day the store holds only 8 option contracts of never takes the place of the lines the running app kept, today or on the next start; it is named as a day with too few strikes",\n      2000 < left_ < 3000 and is_live() and f1.get("thin", {}).get("N") == f2["thin"]["N"] == [late_day.isoformat(), few_day.isoformat()] == f1["missing"]["N"] and f1["thin"]["S"] == f1["thin"]["B"] == []\n      and f1["built"] == 28 and f2["kept"] == 28 and f1["why"] is None, (left_, kept_as("N", few_day), f1, f2))\nold_sig = lambda rules: f"{rules}|{FX.expiry(\'N\', few_day)}|0+{left_}|00000000|1.0000"               # noqa: E731\ngone = []\nfor rules in (1, SL.RULES):\n    fs.drop("N", few_day)\n    fs.put("N", few_day, {k: np.zeros(375) for k in "cghp"}, expiry="x", src="history", sig=old_sig(rules))\n    SL.ensure_history(fs, fdb, DAYS[-1], sessions=5)\n    gone.append(kept_as("N", few_day))\nback = fs.put("N", few_day, seen_live, expiry="x", src="live")\nSL.ensure_history(fs, fdb, DAYS[-1], sessions=5)\ncheck("TC-SPH-0411", "such a day that an older version had kept as history is taken out, so the good lines can be put back, and they stay",\n      gone == [None, None] and back and is_live() and SL.RULES > 1, (gone, back, SL.RULES))\ncheck("TC-SPH-0412", "a day whose recorder began at 11:15 is not read; a whole chain without open interest and volume is, and so is a BankNifty day with a fifth of its candles missing",\n      kept_as("N", late_day) is None and kept_as("N", no_oi) == "history" and not np.isfinite(fs.get("N", no_oi)["c"]).any() and np.isfinite(fs.get("N", no_oi)["g"]).all()\n      and kept_as("B", few_day) == "history", (kept_as("N", late_day), kept_as("N", no_oi), kept_as("B", few_day)))\n\n\ndef held_by_hand(K, close, ixc, step):\n    """The share of the strikes the rules read that has had a price, minute by minute with plain loops."""\n    out = []\n    for each in (max(1, round(0.01 * ixc[0] / step)), 10):\n        n = 0\n        for i, k in enumerate(K):\n            for s in (0, 1):\n                m0 = next((m for m in range(375) if close[i, s, m] == close[i, s, m]), 375)\n                n += sum(abs(k - step * round(ixc[m] / step)) <= each * step + 1e-6 for m in range(m0, 375))\n        out.append(n / (2 * (2 * each + 1) * 375))\n    return min(out)\n\n\nsf = SD.open_stores(fdb)\nsf.load(DAYS[0], DAYS[-1])\nshares = []\nfor src_, d_ in ((sc, few_day), (sf, few_day), (sf, late_day)):\n    K_, cl_, _, _ = src_.chain("N", d_, FX.expiry("N", d_))\n    ic_ = src_.index_day("N", d_)[:, 3]\n    shares.append((SL.held_share(K_, cl_, ic_, 50) if hasattr(SL, "held_share") else -1, held_by_hand(K_, cl_, ic_, 50)))\nK_, cl_, _, _ = sc.chain("N", few_day, FX.expiry("N", few_day))\nic_, near_ = sc.index_day("N", few_day)[:, 3], np.abs(K_ - atm) > 100\nhole = SL.held_share(K_[near_], cl_[near_], ic_, 50) if hasattr(SL, "held_share") else 1\nsc.close(), sf.close()\ncheck("TC-SPH-0413", "the share of the chain that is held, worked out a second time by hand: whole day over 99 %, 8 contracts under 20 %, from 11:15 on about two thirds; a hole around the index counts although most of the ten strikes each side are there; the limit is 75 %",\n      all(abs(a - b) < 1e-9 for a, b in shares) and shares[0][0] > .99 and shares[1][0] < .2 and .6 < shares[2][0] < .72 and hole < .75 and getattr(SL, "ENOUGH", 0) == .75, (shares, hole))\n# candles that stop, or have a hole of hours: every strike has had a price, so only the minutes show it\nhole_day, stop_day = DAYS[-6], DAYS[-7]\nfor d_, a_, b_ in ((hole_day, 60, 100), (stop_day, 45, 375), (DAYS[-8], 60, 90)):        # 40 minutes, from 10:00 on, half an hour\n    for f_ in ("backtest.db", "recorder/NIFTY.db"):\n        wc = sqlite3.connect(few / f_)\n        if wc.execute("SELECT 1 FROM sqlite_master WHERE name=\'bt_c1m\' AND type=\'table\'").fetchone():\n            wc.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND grp_id IN (SELECT grp_id FROM bt_groups WHERE instrument_type<>\'SPOT\')", on_day(d_, a_, b_))\n        else:\n            wc.execute(f"DELETE FROM backtest_candles_1m WHERE {OF}", on_day(d_, a_, b_))\n        wc.commit(), wc.close()\nfor d_ in (hole_day, stop_day, DAYS[-8]):\n    fs.drop("N", d_), fs.put("N", d_, seen_live, expiry="x", src="live")\ns2 = SD.open_stores(fdb)\ns2.load(DAYS[0], DAYS[-1])\nmins = []\nfor d_ in (hole_day, stop_day, DAYS[-8]):\n    K_, cl_, _, _ = s2.chain("N", d_, FX.expiry("N", d_))\n    ic_ = s2.index_day("N", d_)[:, 3]\n    by_hand = sum(sum(cl_[i, s, m] == cl_[i, s, m] for i, k in enumerate(K_) for s in (0, 1) if abs(k - 50 * round(ic_[m] / 50)) <= 500) >= 10.5 for m in range(375))\n    mins.append((SL.filled_minutes(K_, cl_, ic_, 50) if hasattr(SL, "filled_minutes") else -1, by_hand, SL.held_share(K_, cl_, ic_, 50) if hasattr(SL, "held_share") else -1))\ns2.close()\nf3 = SL.ensure_history(fs, fdb, DAYS[-1], sessions=10)\ncheck("TC-SPH-0416", "a day whose option candles stop at 10:00, or have a hole of 40 minutes, takes no live day\'s place although every strike has had a price; a gap of half an hour is no reason to leave a day out",\n      [kept_as("N", d_) for d_ in (hole_day, stop_day, DAYS[-8])] == ["live", "live", "history"] and {hole_day.isoformat(), stop_day.isoformat()} <= set(f3.get("thin", {}).get("N", []))\n      and [m[0] for m in mins] == [m[1] for m in mins] == [335, 45, 345] and all(m[2] > .95 for m in mins), (f3, mins))\nwith_oi, without = dict(seen_live), {**seen_live, "c": np.full(375, np.nan)}\ngot_ = []\nfor x in (with_oi, without):\n    fs.drop("N", no_oi), fs.put("N", no_oi, x, expiry="x", src="live")\n    f4 = SL.ensure_history(fs, fdb, DAYS[-1], sessions=3)\n    got_.append((kept_as("N", no_oi), no_oi.isoformat() in f4.get("thin", {}).get("N", [])))\ncheck("TC-SPH-0417", "a stored day without open interest does not take the place of a live day that has it; one that has none either is replaced",\n      got_ == [("live", True), ("history", False)], got_)\nfs.close()\nfr = run(db=fdb)\nbefore_ = FX.t915(stop_day)\ncheck("TC-SPH-0414", "a backtest leaves the thin days of that index out, says how many, and trades every day before them as with the whole store",\n      fr["summary"]["diag_snx"].get("days_no_nifty_chain", 0) == dg.get("days_no_nifty_chain", 0) + 4 and [KEY(t) for t in fr["trades"] if t.exit_ts < before_] == [KEY(t) for t in T if t.exit_ts < before_], fr["summary"]["diag_snx"])\nshutil.rmtree(few)\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_engine.py': [
        ('                miss = {SAY[ix]: len(v) for ix, v in (r.get("missing") or {}).items() if v}\n',
         '                miss, thin = ({SAY[ix]: len(v) for ix, v in (r.get(k) or {}).items() if v} for k in ("missing", "thin"))\n                few = f"; too little of the option chain stored for {thin}, any lines the app kept itself stay" if thin else ""      # ── THIN_HISTORY_20261229 ──\n'),
        ('                                f"worked out, {r.get(\'kept\', 0)} known; missing {miss or \'none\'}; {r.get(\'why\') or \'complete\'}; "\n',
         '                                f"worked out, {r.get(\'kept\', 0)} known; missing {miss or \'none\'}{few}; {r.get(\'why\') or \'complete\'}; "\n'),
        ('    def _say_gauge(self, m: int, x: float) -> None:\n',
         '    def _say_gauge(self, m: int, x: float) -> None:\n        if GAUGE_SAY_M <= m <= mm(self.cfg["break_until"]) and np.isfinite(x) and self.live.legs["break"]["on"] and not self._hist_busy:\n            # ── THIN_HISTORY_20261229 ── the gauge reads, but an index has too few days behind it and takes no part: said once\n            few = {SAY[ix]: len(self.past[ix]) for ix in self.chains if len(self.past[ix]) < core.GAUGE_MIN}\n            if few:\n                self.gm.alert_once("gauge_short", "SNX_GAUGE_SHORT", f"The range break is judged without {in_words(few)} today: of the {core.GAUGE_MIN} earlier days "\n                                   f"needed, {\' and \'.join(str(n) for n in few.values())} are stored. A backtest can show other trades.", "warning")\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_lines.py': [
        ('  live      what the running app saw itself, minute by minute; a history day takes its place, never the other way round\n',
         "  live      what the running app saw itself, minute by minute; a history day takes its place, never the other way round\n── THIN_HISTORY_20261229 ── (TD-422, DEF-409) A stored day that holds under 75 % of the strikes the rules read (a recorder\nthat keeps only a few), or that has fewer than 338 minutes with option candles (it stopped, or has a hole), is no history\nday: it is not kept, takes no live day's place, and one kept by an older version goes. A stored day without open interest\nis kept, but does not take the place of a live day that has it.\n"),
        ('RULES = 1                                # one more whenever chain_lines or the reading of the stores changes: all days are read again\n',
         'RULES = 2                                # one more whenever chain_lines or the reading of the stores changes: all days are read again\nENOUGH = 0.75                            # ── THIN_HISTORY_20261229 ── held_share of a day that counts; the leanest whole day since Aug 2023 has 0.85\nMINUTES = 338                            # as the running app: a day with fewer known minutes is not kept; the leanest since Aug 2023 has 350\nTHIN = "too little of the option chain stored"\n'),
        ('    return f"{RULES}|{expiry}|{candles}|{zlib.crc32(np.asarray(ix_day, \'<f8\').tobytes()):08x}|{ur:.4f}"\n\n\n',
         '    return f"{RULES}|{expiry}|{candles}|{zlib.crc32(np.asarray(ix_day, \'<f8\').tobytes()):08x}|{ur:.4f}"\n\n\ndef filled_minutes(K: np.ndarray, close: np.ndarray, ix: np.ndarray, step: int) -> int:\n    """── THIN_HISTORY_20261229 ── In how many minutes a quarter or more of the ten strikes each side has a candle of its own: held_share\n    counts a price until the end of the day, so it does not see candles that stop at noon."""\n    near = np.abs(np.asarray(K, float)[:, None] - step * np.round(ix / step)[None, :]) <= 10 * step + 1e-6\n    return int(((np.isfinite(close).sum(1) * near).sum(0) >= 0.25 * 2 * 21).sum())\n\n\ndef held_share(K: np.ndarray, close: np.ndarray, ix: np.ndarray, step: int) -> float:\n    """── THIN_HISTORY_20261229 ── How much of what core.chain_lines reads a stored day holds, 0 .. 1: of the strikes within 1 % of\n    the index (open interest) and of the ten each side (rupees traded), calls and puts, minute by minute, the part that has had a\n    price that day; the smaller of the two."""\n    dist = np.abs(np.asarray(K, float)[:, None] - step * np.round(ix / step)[None, :])\n    has = np.isfinite(core.carry(close)).sum(1)            # (strikes, 375): 0, 1 or 2 sides\n    return min(float((has * (dist <= n * step + 1e-6)).sum()) / (2 * (2 * n + 1) * core.NB)\n               for n in (max(1, round(0.01 * float(ix[0]) / step)), 10))\n\n\n'),
        ('        K, close, vol, oi = src.chain(ix, day, expiry)\n',
         '        K, close, vol, oi = src.chain(ix, day, expiry)\n        # ── THIN_HISTORY_20261229 ── too little to read: a live day stays as it is, a history day goes\n        I, step = A[:, 3], core.STEP[ix]\n        if held_share(K, close, I, step) < ENOUGH or filled_minutes(K, close, I, step) < MINUTES:\n            if store.signature(ix, day) is not None:\n                store.drop(ix, day)\n            out[ix] = THIN\n            continue\n        seen = store.get(ix, day)\n        if seen and seen["src"] == LIVE and np.isfinite(seen["c"]).any() and held_share(K, np.where(oi > 0, oi, np.nan), I, step) < ENOUGH:\n            out[ix] = THIN                                # the live day has open interest, the stored one does not\n            continue\n'),
        ('    "last": the last session the stores have, "missing": {index: [days without a reading]}, "why": words or None}."""\n    out = {"built": 0, "kept": 0, "sessions": 0, "last": None, "missing": {ix: [] for ix in core.INDEXES}, "why": None}\n',
         '    "last": the last session the stores have, "missing": {index: [days without a reading]}, "thin": those of them with too little\n    of the option chain stored, "why": words or None}."""\n    out = {"built": 0, "kept": 0, "sessions": 0, "last": None, "missing": {ix: [] for ix in core.INDEXES}, "thin": {ix: [] for ix in core.INDEXES}, "why": None}\n'),
        ('                    out["missing"][ix].append(d.isoformat())\n',
         '                    out["missing"][ix].append(d.isoformat())\n                    if how == THIN:\n                        out["thin"][ix].append(d.isoformat())\n'),
    ],
    'backend/app/engine/snx_v1/test_sphinx_engine.py': [
        ('    ch = SphinxFeed(lambda: None).chains(D1)\n',
         '    import app.fetcher.zerodha_instruments as ZI                # ── THIN_HISTORY_20261229 ── the list leaves out expired contracts by the clock:\n    real_now, ZI._now = ZI._now, lambda: datetime(D1.year, D1.month, D1.day, 9, 5, tzinfo=ZI.IST)     # hold it at D1, or this fails from 30 Dec 2026 on\n    try:\n        ch = SphinxFeed(lambda: None).chains(D1)\n    finally:\n        ZI._now = real_now\n'),
        ('# backend/app/engine/snx_v1/test_sphinx_engine.py — ── SNX_V1_20261228 ── TC-SPH-0150…0210, 0240…0266, 0291, 0311, 0334…0339 (0240 on: ── SNX_LIVE_SAFE_20261228 ──), 0350…0365 (── SNX_WEEKEND_20261229 ──)\n',
         '# backend/app/engine/snx_v1/test_sphinx_engine.py — ── SNX_V1_20261228 ── TC-SPH-0150…0210, 0240…0266, 0291, 0311, 0334…0339 (0240 on: ── SNX_LIVE_SAFE_20261228 ──), 0350…0365 (── SNX_WEEKEND_20261229 ──), 0415, 0418 (── THIN_HISTORY_20261229 ──)\n'),
        ('    check("TC-SPH-0201", "before the engine is up the route answers with the same fields, all empty", e["ok"] and not e["running"] and set(adm) == set(e), set(adm) ^ set(e))\n\n',
         '    check("TC-SPH-0201", "before the engine is up the route answers with the same fields, all empty", e["ok"] and not e["running"] and set(adm) == set(e), set(adm) ^ set(e))\n\n    # ── THIN_HISTORY_20261229 ── (TD-422, DEF-409)\n    d = date(2026, 12, 29)\n    thin = {"sessions": 60, "last": "2026-12-28", "built": 1, "kept": 150, "missing": {"S": [], "N": ["2026-12-24", "2026-12-28"], "B": ["2026-12-28"]},\n            "thin": {"S": [], "N": ["2026-12-24", "2026-12-28"], "B": []}, "why": None}\n    said = []\n    for r in (thin, {**thin, "thin": {"S": [], "N": [], "B": []}}):\n        _, eng, _ = build(d, history=lambda s, u, r=r: r)\n        del LOG[:]\n        eng._history_start(d)\n        said.append(next((x for x in LOG if x.startswith("[SNX][HISTORY]")), ""))\n    check("TC-SPH-0415", "the log line of the option history says how many days of which index the store holds too little of; with none of them it is the line it was",\n          "missing {\'NIFTY\': 2, \'BankNifty\': 1}; too little of the option chain stored for {\'NIFTY\': 2}, any lines the app kept itself stay; complete;" in said[0]\n          and "too little" not in said[1] and "missing {\'NIFTY\': 2, \'BankNifty\': 1}; complete;" in said[1], said)\n    got = {}\n    for n in (0, 8):\n        wipe()\n        st = new_store(D1)\n        for d_ in st.days("N")[:-n or None]:\n            st.drop("N", d_)\n        mgr, eng, k = build(D1, store=st, morning_on=False, evening_on=False)\n        run(eng, at(D1, "09:05"), at(D1, "10:10"))\n        got[n] = (len(eng.past["N"]), eng.gauge_at is not None, [a[1] for a in ALERTS if a[0] == "SNX_GAUGE_SHORT"], codes_of("SNX_GAUGE_OFF"))\n    check("TC-SPH-0418", "NIFTY has no earlier days while Sensex and BankNifty have theirs: the gauge reads without it, and that is said once, in words; with 8 days nothing is said",\n          got[0][:2] == (0, True) and len(got[0][2]) == 1 and "without NIFTY today: of the 8 earlier days needed, 0 are stored" in got[0][2][0] and got[0][3] == []\n          and got[8] == (8, True, [], []), got)\n\n'),
    ],
    'backend/app/event_bus/alert_words.py': [
        ('   std=("{N}: some prices are missing", "One part of the strategy waits for prices. The rest goes on."))\n',
         '   std=("{N}: some prices are missing", "One part of the strategy waits for prices. The rest goes on."))\n_k("one_short", "warning", "{N}: range break with less data", "{raw}", std=("{N}: some history is missing", "One part of the strategy has less data than usual. The rest goes on."))   # ── THIN_HISTORY_20261229 ──\n'),
        ('    "close_all": "CLOSE_ALL",\n',
         '    "close_all": "CLOSE_ALL", "one_short": "SNX_GAUGE_SHORT",\n'),
    ],
    'backend/app/event_bus/test_alert_words.py': [
        ('    ("SNX_PART_FILL", "SENSEX26D3185000CE: Zerodha shows 120 units, the app 200. It sells the 120 that are there; the others were closed outside the app. At what price is not known: ₹70.00 is counted for them, compare the result with Kite.", "part_there"),\n',
         '    ("SNX_PART_FILL", "SENSEX26D3185000CE: Zerodha shows 120 units, the app 200. It sells the 120 that are there; the others were closed outside the app. At what price is not known: ₹70.00 is counted for them, compare the result with Kite.", "part_there"),\n    ("SNX_GAUGE_SHORT", "The range break is judged without NIFTY today: of the 8 earlier days needed, 0 are stored. A backtest can show other trades.", "one_short"),      # ── THIN_HISTORY_20261229 ──\n'),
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
print(f"ok {FENCE} applied: a stored day that holds too little of the option chain no longer takes the place of the lines the app kept. On a server that trades Sphinx, run restore_lines.py in the same go, before 08:00. Commit the changed files and this script.")
