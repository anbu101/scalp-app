#!/usr/bin/env python3
# apply_index_recorder.py — fence INDEX_RECORDER_20261229 (TD-423, DEF-410)
# 29 Dec 2026. A Sphinx backtest of 28 and 29 Dec made other trades than the server: the BankNifty download ends on 24 Dec, so the range
# break was judged on two indexes instead of three, and nothing said so. Now:
#   1. Every trading evening from 15:50 the admin's Mac also stores the Sensex (nearest week) and BankNifty (month) candles from Kite, in
#      recorder/SENSEX.db and recorder/BANKNIFTY.db; missed days are fetched later while their contracts live. Never on a server.
#   2. Sphinx and Beacon backtests read such a day when the download does not have it. The download goes first, unless it was cut off.
#   3. Without either, Sphinx' range break takes the readings the app kept itself, and the run counts those days.
#   4. The result page and the CSV name the days without candles and say what the run did there, also of days the first trades look
#      back on. A weekend or evening option whose next session is not stored is left out, not sold a day late. Whole days: no change.
#   5. A day that stays incomplete is told on Telegram once and stays on the recorder card.
# Run: python3 apply_index_recorder.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'INDEX_RECORDER_20261229'
PARENTS = {'backend/app/backtest/snx/backtest_snx_runner.py': 'LIVE_FILL_20261229', 'backend/app/backtest/snx/sphinx_sim.py': 'LIVE_FILL_20261229', 'backend/app/backtest/bb3/backtest_bb3_runner.py': 'LIVE_FILL_20261229', 'backend/app/backtest/bb3/beacon_sim.py': 'LIVE_FILL_20261229', 'frontend/src/pages/backtest/sphinxConfig.js': 'BOUGHT_DAY_20261229', 'backend/app/recorder/rec_jobs.py': 'REC_SWITCH_20261226'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_index_recorder.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/recorder/test_rec_index.py', 'backend/app/recorder/test_recorder.py', 'backend/app/recorder/test_rec_switch.py', 'backend/app/recorder/test_rec_compact.py', 'backend/app/backtest/snx/test_snx_recorded.py', 'backend/app/backtest/snx/test_snx_runner.py', 'backend/app/backtest/bb3/test_bb3_recorded.py', 'backend/app/backtest/bb3/test_bb3_runner.py', 'frontend/scripts/test_data_notes.mjs', 'frontend/scripts/test_recorder_text.mjs', 'frontend/scripts/test_snx_config.mjs', 'frontend/scripts/test_bb3_config.mjs']
EDITS = {
    'backend/app/backtest/bb3/backtest_bb3_runner.py': [
        ('#   R6  One trade open at a time, whatever the leg.\n',
         '#   R6  One trade open at a time, whatever the leg.\n#   R7  ── INDEX_RECORDER_20261229 ── (DEF-410) A day the download does not have is read from recorder/BANKNIFTY.db beside\n#       db_path when this computer recorded it whole (the index alone also from a day recorded in part). Days that are\n#       stored nowhere are named in diag "data_notes"; a run over whole days has no such entry.\n'),
        ('from app.backtest.bb3 import beacon_sim as sim\n',
         'from app.backtest.bb3 import beacon_sim as sim\nfrom app.backtest.util import index_days as idd\nfrom app.backtest.util.day_source import dhan_chain_whole\n'),
        ('    """Read-only access to the BankNifty download."""\n',
         '    """Read-only access to the BankNifty download, and to the days this computer recorded itself (R7)."""\n'),
        ('    def __init__(self, path: Path):\n',
         '    def __init__(self, path: Path, own: Optional[Path] = None):\n        self.own = Corpus(own) if own is not None and _spot_group(own) is not None else None      # ── INDEX_RECORDER_20261229 ──\n        self.whole = idd.whole_days(own) if self.own else set()\n        self.recorded: set = set()                        # the days read from there, options and index\n'),
        ('        self.conn.close()\n',
         '        self.conn.close()\n        if self.own:\n            self.own.close()\n\n    def _add_recorded(self, out: Dict[date, dict], d0: date, d1: date) -> None:\n        """R7: the download goes first, one source a day."""\n        for d, day in self.own.spot_days(d0, d1).items():\n            if len(day) < sim.MIN_CANDLES:\n                continue\n            there = len(out.get(d, {})) >= sim.MIN_CANDLES\n            if there and dhan_chain_whole(self.conn, d, UNDERLYING):      # (a download that was cut off has too few strikes)\n                continue\n            if d.isoformat() in self.whole:\n                out[d] = day\n                self.recorded.add(d)\n            elif not there:\n                out[d] = day\n'),
        ('                out[d] = day\n        return out\n',
         '                out[d] = day\n        if self.own:\n            self._add_recorded(out, d0, d1)\n        return out\n'),
        ('        """R2: the nearest expiry with option candles that day."""\n',
         '        """R2: the nearest expiry with option candles that day."""\n        if d in self.recorded:\n            return self.own.front_expiry(d)\n'),
        ('        """-> ({(strike, side): {minute: (o, h, l, c, volume)}}, {(strike, side): tradingsymbol})."""\n',
         '        """-> ({(strike, side): {minute: (o, h, l, c, volume)}}, {(strike, side): tradingsymbol})."""\n        if d in self.recorded:\n            return self.own.option_day(d, expiry)\n'),
        ('    src = Corpus(path)\n',
         '    src = Corpus(path, idd.recorded_path(db_path, UNDERLYING))\n'),
        ('        diag["days_no_options"] = sum(1 for s in inrange if s["expiry"] is None)\n',
         '        diag["days_no_options"] = sum(1 for s in inrange if s["expiry"] is None)\n        n_rec = sum(1 for s in inrange if s["date"] in src.recorded)      # ── INDEX_RECORDER_20261229 ──\n        if n_rec:\n            diag["days_recorded"] = n_rec\n        _sold_in(sessions)\n'),
        ('                      start=date_from, end=date_to, progress=prog, cancelled=cancel_cb)\n',
         '                      start=date_from, end=date_to, progress=prog, cancelled=cancel_cb)\n        nights = {t["day"] for t in res["trades"] if t["leg"] == "weekend"}\n        notes = _notes(sessions, inrange, date_from, date_to, [d for d in res["unsold"] if d not in nights])\n        if notes:                                                         # ── INDEX_RECORDER_20261229 ──\n            diag["data_notes"] = notes\n'),
        ('            "strategy_id": strategy_id}\n',
         '            "strategy_id": strategy_id}\n\n\ndef _sold_in(sessions: list) -> None:\n    """── INDEX_RECORDER_20261229 ── s["sold_in"] = the trading day after a session, only where that day is not stored."""\n    from app.utils.market_hours import is_trading_day\n    if not sessions:\n        return\n    gone = sorted(set(idd.finished_sessions(sessions[0]["date"], sessions[-1]["date"])) - {s["date"] for s in sessions})\n    for s, nxt in zip(sessions, sessions[1:]):\n        x = next((g for g in gone if s["date"] < g), None)\n        if x is not None and x < nxt["date"]:\n            s["sold_in"] = x\n    x = sessions[-1]["date"] + timedelta(days=1)\n    while not is_trading_day(x):\n        x += timedelta(days=1)\n    sessions[-1]["sold_in"] = x\n\n\ndef _notes(sessions: list, inrange: list, d0: date, d1: date, unsold: List[date]) -> List[str]:\n    """── INDEX_RECORDER_20261229 ── What the run says about candles that are not stored, in words (R7). unsold = the days on\n    which a weekend call was asked for whose next session is not stored."""\n    out: List[str] = []\n    lost = set(idd.finished_sessions(d0, d1)) - {s["date"] for s in sessions}\n    if lost:\n        out.append(f"BankNifty candles are missing for {idd.days_words(lost)}: {idd.these(lost)} {\'was\' if len(lost) == 1 else \'were\'} not tested, "\n                   f"and the signals of the days after can differ from live. {idd.GET_THEM}")\n    bare = {s["date"] for s in inrange if s["expiry"] is None and s["date"].isoformat() not in WRONG_CONTRACT_DAYS}\n    if bare:\n        out.append(f"BankNifty option candles are missing for {idd.days_words(bare)}: no trade could be made on {idd.these(bare)}. {idd.GET_THEM}")\n    if unsold:\n        n = len(unsold)\n        out.append(f"Beacon asked for a weekend call on {idd.days_words(unsold)}. {\'It is\' if n == 1 else \'They are\'} left out: "\n                   f"the session{\'\' if n == 1 else \'s\'} {\'it\' if n == 1 else \'they\'} would be sold in {\'is\' if n == 1 else \'are\'} not stored.")\n    return out\n'),
    ],
    'backend/app/backtest/bb3/beacon_sim.py': [
        ('    cand = []\n',
         '    cand, unsold = [], []\n'),
        ('                cand.append(t)\n        if w.get("on") and i + 1 < N:\n',
         '                cand.append(t)\n        to = sessions[i].get("sold_in")                   # ── INDEX_RECORDER_20261229 ── the next trading day, when it is not stored\n        if to is not None:\n            if core.weekend_ok(cfg, days[i], lv[i], (to - sessions[i]["date"]).days, str(sessions[i].get("expiry") or "") < to.isoformat()):\n                unsold.append(sessions[i]["date"])\n                if i + 1 < N:\n                    skip("weekend call: the next session is not stored")\n            if i + 1 < N:                                 # never sold on a later day\n                continue\n        if w.get("on") and i + 1 < N:\n'),
        ('                if not ch.opt or not ch2.opt:\n',
         '                if not ch.opt or not ch2.opt:\n                    unsold += [sessions[i]["date"]] if ch.opt else []\n'),
        ('            "watched": sum(1 for t in cand if t["shadow"])}\n',
         '            "watched": sum(1 for t in cand if t["shadow"]), "unsold": unsold}\n'),
    ],
    'backend/app/backtest/snx/backtest_snx_runner.py': [
        ('#       date_to (it sells the last weekend or evening option). No trade is opened there.\n',
         '#       date_to (it sells the last weekend or evening option). No trade is opened there.\n#   R7  ── INDEX_RECORDER_20261229 ── (DEF-410) Days whose candles are not stored are named in diag "data_notes", with what that\n#       means for the run (_notes). A weekend or evening option whose next session is not stored is left out, never sold a day later.\n'),
        ('from app.backtest.snx import sphinx_sim as sim\n',
         'from app.backtest.snx import sphinx_sim as sim\nfrom app.backtest.util import index_days as idd\n'),
        ('                      slip_pct=float(cfg["slippage_pct"]), left_of=left_of(src.sessions), progress=prog, cancelled=cancel_cb,\n',
         '                      slip_pct=float(cfg["slippage_pct"]), left_of=left_of(src.sessions), progress=prog, cancelled=cancel_cb, sold_in=_sold_in(src, begin, date_to),\n'),
        ('            diag[f"days_no_{data.WORDS[ix].lower()}_chain"] = n\n',
         '            diag[f"days_no_{data.WORDS[ix].lower()}_chain"] = n\n    for ix in core.INDEXES:                                # ── INDEX_RECORDER_20261229 ── only when there is something to say\n        n = sum(d in src.recorded.get(ix, ()) for d in res["span"])\n        if n:\n            diag[f"days_recorded_{data.WORDS[ix].lower()}"] = n\n        n = len(res["live"].get(ix, ()))                   # also of the sessions the first days look back on\n        if n:\n            diag[f"days_gauge_seen_by_app_{data.WORDS[ix].lower()}"] = n\n    notes = _notes(src, res, cfg, begin, date_to)\n    if notes:\n        diag["data_notes"] = notes\n'),
        ('            "strategy_id": strategy_id}\n',
         '            "strategy_id": strategy_id}\n\n\ndef _not_there(src, a: date, b: date) -> set:\n    """── INDEX_RECORDER_20261229 ── The trading days from a to b without Sensex candles: the exchange\'s calendar knows them, or the\n    other two indexes have them (not the special sessions of a Saturday or Sunday: the app does not trade them)."""\n    held = {d for ix in ("N", "B") for d, n in src._n[ix].items() if n >= core.MIN_CANDLES and a <= d <= b and d.weekday() < 5}\n    return (held | set(idd.finished_sessions(a, b))) - set(src.sessions)\n\n\ndef _sold_in(src, begin: date, end: date) -> Dict[date, date]:\n    """── INDEX_RECORDER_20261229 ── {a tested session: the trading day after it}, only where that day is not stored."""\n    from app.utils.market_hours import is_trading_day\n    s, out = src.sessions, {}\n    gone = sorted(_not_there(src, begin, s[-1]))\n    for d, nxt in zip(s, s[1:] + [None]):\n        if not begin <= d <= end:\n            continue\n        x = next((g for g in gone if d < g), None) if nxt else d + timedelta(days=1)\n        while nxt is None and not is_trading_day(x):\n            x += timedelta(days=1)\n        if x is not None and (nxt is None or x < nxt):\n            out[d] = x\n    return out\n\n\ndef _notes(src, res: dict, cfg: dict, begin: date, end: date) -> List[str]:\n    """── INDEX_RECORDER_20261229 ── What the run says about candles that are not stored, in words: which days, what it did there."""\n    out: List[str] = []\n    span, gaps, live = [d for d in res["span"] if d.weekday() < 5], res["gaps"], res["live"]\n    USUAL = "no usual range yet"\n\n    def cause(ix, d) -> set:\n        """The days whose candles are missing when index ix cannot be read on day d: that day, or some of those its usual day range is made of."""\n        if (ix, d) not in gaps:\n            return set()\n        if gaps[(ix, d)] != USUAL:\n            return {d}\n        i = src._pos[d]\n        return {x for x in src.sessions[max(0, i - core.RANGE_DAYS):i] if src.index_day(ix, x) is None}\n\n    # Sensex: a session without it is not there at all; a session without its options is not tested.\n    lost = _not_there(src, begin, end) | {d for d in span if gaps.get(("S", d), USUAL) != USUAL}\n    if lost:\n        out.append(f"Sensex candles are missing for {idd.days_words(lost)}: {idd.these(lost)} {\'was\' if len(lost) == 1 else \'were\'} not tested, "\n                   f"and the days after can differ from live. {idd.GET_THEM}")\n    night = " and ".join(w for w, on in (("weekend", cfg["weekend_on"]), ("evening", cfg["evening_on"])) if on)\n    named = {"S": set(lost)}\n    for ix in ("N", "B"):\n        by = {d: cause(ix, d) for d in span if d not in lost}\n        by = {d: c for d, c in by.items() if c}\n        why = named[ix] = set().union(*by.values())       # the days without candles\n        late = {d for d in by if gaps[(ix, d)] == USUAL}  # the days that only miss the usual day range because of them\n        seen = {d for d in by if d in live.get(ix, ())}\n        blind = set(by) - seen\n        other = "B" if ix == "N" else "N"\n        few = "one index" if any((other, d) in gaps and d not in live.get(other, ()) for d in blind) else "two indexes"\n        say = []\n        if cfg["break_on"] and blind:\n            on = f" on {idd.days_words(blind)}" if seen else ""\n            which = "the days after can" if not blind & why else f"{idd.these(blind & why)} {\'and the days after \' if blind & late else \'\'}can"\n            say.append(f"The range break was judged on {few} instead of three{on}, so {which} differ from live.")\n        if cfg["break_on"] and seen:\n            say.append(f"The range break used what the app itself had read while it ran{\' on \' + idd.days_words(seen) if blind else \'\'}.")\n        if night and any(gaps[(ix, d)] in ("no index candles", USUAL) for d in by):\n            say.append(f"The {night} trade was judged without {data.WORDS[ix]}{\' as well\' if say else \', so it can differ from live\'}.")\n        if say:\n            out.append(f"{data.WORDS[ix]} candles are missing for {idd.days_words(why)}. {\' \'.join(say)} {idd.GET_THEM}")\n    # what the first days look back on: the gauge over 20 sessions, the evening trade\'s price check over 59\n    for ix in core.INDEXES:\n        far = core.USUAL_BACK if ix == "S" and cfg["evening_on"] and cfg["evening_price_check"] else core.GAUGE_DAYS if cfg["break_on"] else 0\n        past = [d for d in res["before"][-far:] if d.weekday() < 5] if far else []\n        if not past:\n            continue\n        seen = {d for d in past if cause(ix, d) and d in live.get(ix, ())}\n        blind = set().union(*(cause(ix, d) for d in past if d not in seen)) | (_not_there(src, past[0], begin - timedelta(days=1)) if ix == "S" else set())\n        for days, words in ((blind - named[ix], "Sphinx compares each day with the sessions before it, so the first trades of this run can differ from live."),\n                            (set().union(*(cause(ix, d) for d in seen)) - blind - named[ix], "The range break used what the app itself had read while it ran.")):\n            if days:\n                out.append(f"{data.WORDS[ix]} candles are missing for {idd.days_words(days)}, before the first day of this run. {words} {idd.GET_THEM}")\n    if res["unsold"]:\n        n = len(res["unsold"])\n        out.append(f"Sphinx asked for a trade on the evening of {idd.days_words(res[\'unsold\'])}. {\'It is\' if n == 1 else \'They are\'} left out: "\n                   f"the session{\'\' if n == 1 else \'s\'} {\'it\' if n == 1 else \'they\'} would be sold in {\'is\' if n == 1 else \'are\'} not stored.")\n    return out\n'),
    ],
    'backend/app/backtest/snx/sphinx_data.py': [
        ('all beside db_path. A file may be in the usual or in the smaller format (compact_store.py). In the smaller one a price that\n',
         'and, for a Sensex or BankNifty day the download does not have, the candles this computer recorded itself (recorder/SENSEX.db,\nrecorder/BANKNIFTY.db; ── INDEX_RECORDER_20261229 ──): the options of days recorded whole only, one source a day, the download\ngoes first. All beside db_path. A file may be in the usual or in the smaller format (compact_store.py). In the smaller one a price that\n'),
        ('from app.backtest.util.day_source import open_ro\n',
         'from app.backtest.util import index_days as _id\nfrom app.backtest.util.day_source import dhan_chain_whole, open_ro\n'),
        ('NOT_MONTHLY = frozenset(("2024-01-25", "2024-04-24"))\n',
         'NOT_MONTHLY = frozenset(("2024-01-25", "2024-04-24"))\nNOT_A_GAP = ("before 1 Aug 2023", "not the monthly contract")      # ── INDEX_RECORDER_20261229 ── chain_of: no download changes these\n'),
        ('    def __init__(self, files: Dict[str, _File], recorder: Optional[_File]):\n',
         '    def __init__(self, files: Dict[str, _File], recorder: Optional[_File], own: Optional[Dict[str, _File]] = None):\n'),
        ('        self.files, self.recorder = files, recorder\n',
         '        self.files, self.recorder = files, recorder\n        self.own = own or {}                              # ── INDEX_RECORDER_20261229 ── Sensex and BankNifty as recorded here\n        self.recorded: Dict[str, set] = {ix: set() for ix in self.own}       # the days read from there, options and index\n'),
        ('        for f in (*self.files.values(), self.recorder):\n',
         '        for f in (*self.files.values(), self.recorder, *self.own.values()):\n'),
        ('                        raw[d] = {**by, **raw.get(d, {})}\n',
         '                        raw[d] = {**by, **raw.get(d, {})}\n            if f is not None and ix in self.own:\n                self._take_recorded(ix, d0, d1, raw)\n'),
        ('        return self.sessions\n',
         '        return self.sessions\n\n    def _take_recorded(self, ix: str, d0: date, d1: date, raw: Dict[date, Dict[int, tuple]]) -> None:\n        """── INDEX_RECORDER_20261229 ── A day the download does not have whole (a download that was cut off: too few strikes) is read\n        from what this computer recorded, when that is whole. The index alone is also taken from a day recorded in part: there is\n        no other. Whole is judged as the recorder judges it (rec_index.corpus_has)."""\n        f, whole = self.own[ix], _id.whole_days(self.own[ix].path)\n        self.recorded[ix] = set()\n        until = lambda by: max((m for m in by if 0 <= m < core.NB), default=-1)      # noqa: E731\n        for d, by in f.index_rows(d0, d1).items():\n            if until(by) < WHOLE:\n                continue\n            there = until(raw.get(d, {})) >= WHOLE\n            if there and dhan_chain_whole(self.files[ix].conn, d, NAMES[ix]):\n                continue\n            if d.isoformat() in whole:\n                raw[d] = by\n                self.recorded[ix].add(d)\n            elif not there:\n                raw[d] = by\n\n    def _of(self, ix: str, d: date) -> _File:\n        """The file the options of that day are read from."""\n        return self.own[ix] if d in self.recorded.get(ix, ()) else self.files[ix]\n'),
        ('        return next((e for e in self.expiries.get(ix, []) if e >= s), None)\n',
         '        mine = self.own[ix].expiries if ix in self.own else []                 # ── INDEX_RECORDER_20261229 ──\n        known = mine if d in self.recorded.get(ix, ()) else self.expiries.get(ix, [])\n        return next((e for e in known if e >= s), None) or next((e for e in mine if e >= s), None)\n'),
        ('        n, r = self.files[ix].count(e, d), 0\n',
         '        n, r = self._of(ix, d).count(e, d), 0\n        if d in self.recorded.get(ix, ()):                # ── INDEX_RECORDER_20261229 ── (another number once the day is downloaded: it is read again)\n            n, r = 0, n\n'),
        ('        a = self.files[ix].day_rows(expiry, d)\n',
         '        a = self._of(ix, d).day_rows(expiry, d)\n'),
        ('        return None if isinstance(how, str) else Options(self.files["S"], d, how[0])\n',
         '        return None if isinstance(how, str) else Options(self._of("S", d), d, how[0])\n'),
        ('    return Stores(files, rec) if files else None\n',
         '    own = {ix: _file(_id.recorded_path(main, NAMES[ix]), NAMES[ix]) for ix in ("S", "B") if ix in files}     # ── INDEX_RECORDER_20261229 ──\n    return Stores(files, rec, {ix: f for ix, f in own.items() if f is not None}) if files else None\n'),
    ],
    'backend/app/backtest/snx/sphinx_sim.py': [
        ('from datetime import date\n',
         'from datetime import date\nfrom types import SimpleNamespace\n'),
        ('\nfrom app.engine.snx_v1 import sphinx_core as core\n',
         '\nfrom app.backtest.snx.sphinx_data import NOT_A_GAP\nfrom app.engine.snx_v1 import sphinx_core as core\n'),
        ('    worked out from the stored candles: what the running app saw itself (src "live") would make two machines differ."""\n',
         '    worked out from the stored candles: what the running app saw itself (src "live") would make two machines differ.\n    ── INDEX_RECORDER_20261229 ── Only the gauge, and only on a day whose candles are not stored anywhere (gaps), reads what the\n    running app saw: a reading that is there is nearer to live than none. The run says so."""\n'),
        ('        self.store, self._seen = store, {}\n',
         '        self.store, self._seen = store, {}\n        self.gaps: Dict[tuple, str] = {}                  # (index, day) -> why no candles\n        self.live: Dict[str, set] = {}                    # {index: the days read as the app saw them}\n\n    def seen(self, ix, d):\n        """The day\'s lines for the gauge."""\n        x = self.get(ix, d)\n        if x is None and (ix, d) in self.gaps:\n            x = self.store.get(ix, d)\n            if x is not None:\n                self.live.setdefault(ix, set()).add(d)\n        return x\n'),
        ('\ndef run(src, store, cfg: dict, *, start: date, end: date, first_day: date, lot_of: Callable[[str], int], slip_pct: float,\n',
         '\ndef asks_for_a_night(src, lines, days: List[date], i: int, A: list, cfg: dict, left_of: Callable[[date, str], int]) -> bool:\n    """── INDEX_RECORDER_20261229 ── Do the rules want a weekend or evening option on session i? days = the sessions, with the one\n    it would be sold in also when its candles are not stored."""\n    r = evening_reading(src, lines, days, i, cfg, left_of)\n    wk = weekend_reading(src, days, i, A, r["side"], cfg) if cfg["weekend_on"] else {"night": False, "side": None}\n    return wk["side"] is not None or bool(cfg["evening_on"] and not wk["night"] and r["side"] is not None)\n\n\ndef run(src, store, cfg: dict, *, start: date, end: date, first_day: date, lot_of: Callable[[str], int], slip_pct: float,\n'),
        ('        charges: Callable[[float, float, int], float], left_of: Callable[[date, str], int],\n',
         '        charges: Callable[[float, float, int], float], left_of: Callable[[date, str], int],\n        sold_in: Optional[Dict[date, date]] = None,\n'),
        ('    """-> {"trades", "skipped": {words: count}, "days", "days_traded", "cancelled", "built", "read", "signals": {leg: n}}.\n',
         '    """-> {"trades", "skipped": {words: count}, "days", "days_traded", "cancelled", "built", "read", "signals": {leg: n}}.\n    ── INDEX_RECORDER_20261229 ── sold_in = {a session: the one after it, when that one is not stored}: a weekend or evening trade\n    asked for there is left out and its day is in "unsold", and is never sold on a later day.\n'),
        ('    lines, skipped, trades = Reader(store), {}, []\n',
         '    lines, skipped, trades = Reader(store), {}, []\n    gauge_days = SimpleNamespace(get=lines.seen)\n'),
        ('           "signals": {leg: 0 for leg in core.LEGS}, "missing": {ix: 0 for ix in core.INDEXES}, "no_options": 0, "no_gauge": 0}\n',
         '           "signals": {leg: 0 for leg in core.LEGS}, "missing": {ix: 0 for ix in core.INDEXES}, "no_options": 0, "no_gauge": 0,\n           "gaps": lines.gaps, "live": lines.live, "span": [], "before": [], "unsold": []}\n'),
        ('    out["days"] = len(span)\n',
         '    out["days"], out["span"] = len(span), [days[i] for i in span]\n'),
        ('            out["missing"][ix] += how not in ("built", "kept") and i >= span[0]\n',
         '            out["missing"][ix] += how not in ("built", "kept") and i >= span[0]\n            if how not in ("built", "kept") and how not in NOT_A_GAP:\n                lines.gaps[(ix, days[i])] = how           # ── INDEX_RECORDER_20261229 ──\n'),
        ('    back = range(max(0, span[0] - core.USUAL_BACK), span[0])\n',
         '    back = range(max(0, span[0] - core.USUAL_BACK), span[0])\n    out["before"] = [days[i] for i in back]\n'),
        ('        d, lost = days[i], {leg: 0 for leg in core.LEGS}\n',
         '        d, lost, asked = days[i], {leg: 0 for leg in core.LEGS}, False\n'),
        ('            wk = weekend_reading(src, days, i, A, r["side"], cfg) if rules["weekend"]["on"] else {"night": False, "side": None, "why": None}\n',
         '            wk = weekend_reading(src, days, i, A, r["side"], cfg) if rules["weekend"]["on"] else {"night": False, "side": None, "why": None}\n            to = (sold_in or {}).get(d)                    # ── INDEX_RECORDER_20261229 ──\n            if to is not None:\n                asked = asks_for_a_night(src, lines, days[:i + 1] + [to], i, A, cfg, left_of)\n                if i + 1 < len(days):\n                    r, wk = {"side": None, "why": None}, {"night": True, "side": None, "why": "weekend and evening: the next session is not stored" if asked else None}\n'),
        ('            X = core.gauge({ix: lines.get(ix, d) for ix in core.INDEXES}, SL.recent(lines, days[:i]))\n',
         '            X = core.gauge({ix: lines.seen(ix, d) for ix in core.INDEXES}, SL.recent(gauge_days, days[:i]))\n'),
        ('                skip(f"{leg}: the next session has no option candles")\n',
         '                skip(f"{leg}: the next session has no option candles")\n                asked = True\n'),
        ('            lost[leg] += net < 0\n',
         '            lost[leg] += net < 0\n        if asked and (i, mm(cfg["evening_read"])) > free and not any(t["day"] == d and t["leg"] in core.NIGHTS for t in trades[-2:]):\n            out["unsold"].append(d)\n'),
    ],
    'backend/app/recorder/rec_jobs.py': [
        ('#   after the final pull  one consistent backup copy of NIFTY.db per day\n',
         '#   after the final pull  one consistent backup copy of NIFTY.db per day\n#   15:50    Sensex and BankNifty into files of their own (INDEX_RECORDER_20261229, rec_index.py); the Mac is kept\n#            awake until 16:10 for it, and until 17:25 when a try failed; a day that stays incomplete is told on Telegram\n'),
        ('AWAKE_FROM, AWAKE_UNTIL = 9 * 60, 15 * 60 + 45\n',
         'AWAKE_FROM, AWAKE_UNTIL = 9 * 60, 15 * 60 + 45\nAWAKE_FOR_INDEX = 16 * 60 + 10          # ── INDEX_RECORDER_20261229 ── awake until the Sensex and BankNifty pull of 15:50 is through\n'),
        ('            ensure_awake(now)\n',
         '            ensure_awake(now, AWAKE_FOR_INDEX)\n'),
        ('    watch_missed()\n',
         '    watch_missed()\n    from app.recorder import rec_index as RX          # ── INDEX_RECORDER_20261229 ── Sensex and BankNifty, evenings only, on this same worker\n    RX.run()\n    RX.watch()\n'),
    ],
    'backend/app/recorder/rec_pull.py': [
        ('def _rows_from_df(df) -> List[dict]:\n',
         'def _rows_from_df(df, name: str = RD.UNDERLYING, exch: str = "NFO") -> List[dict]:   # ── INDEX_RECORDER_20261229 ── also SENSEX (BFO) and BANKNIFTY\n'),
        ('            if str(r.get("name") or "").upper() != RD.UNDERLYING:\n',
         '            if str(r.get("name") or "").upper() != name:\n'),
        ('            seg = str(r.get("segment") or "NFO-OPT")\n            if not seg.startswith("NFO"):\n',
         '            seg = str(r.get("segment") or f"{exch}-OPT")\n            if not seg.startswith(exch):\n'),
        ('def app_contracts(d: date) -> set:\n',
         'def app_contracts(d: date, name: str = RD.UNDERLYING) -> set:   # ── INDEX_RECORDER_20261229 ── name: SENSEX, BANKNIFTY\n'),
        ('            if not sym.startswith(RD.UNDERLYING) or sym[len(RD.UNDERLYING):len(RD.UNDERLYING) + 1].isalpha():\n                continue                                   # NIFTY only (not NIFTYNXT50 etc.)\n',
         '            if not sym.startswith(name) or sym[len(name):len(name) + 1].isalpha():\n                continue                                   # this index only (not NIFTYNXT50 etc.)\n'),
    ],
    'backend/app/recorder/rec_routes.py': [
        ('           "health": RJ.health()}                # ── REC_SWITCH_20261226 ── is it recording, who decides, the days missed\n',
         '           "health": RJ.health()}                # ── REC_SWITCH_20261226 ── is it recording, who decides, the days missed\n    try:                                         # ── INDEX_RECORDER_20261229 ── the last Sensex and BankNifty day\n        from app.recorder import rec_index as RX\n        out["index"] = RX.status() if out["enabled"] else None\n    except Exception:\n        out["index"] = None\n'),
    ],
    'frontend/scripts/test_recorder_text.mjs': [
        ('});\nconsole.log(`\\n${pass} passed, ${fail} failed`);\n',
         '});\n// ── INDEX_RECORDER_20261229 ── (TD-423)\ntc("TC-REC-0253", "Sensex and BankNifty: the last evening of each in words, and why the last try failed", () => {\n  const x = (say, day, quality, open = false) => ({ say, day, quality, open });\n  eq(V.recIndexLine({ why: null, files: { SENSEX: x("Sensex", "2026-12-15", "clean"), BANKNIFTY: x("BankNifty", "2026-12-15", "partial", true) } }, F),\n    "Sensex and BankNifty are fetched every trading day from 15:50. Sensex: Tue 15 Dec is recorded whole. BankNifty: Tue 15 Dec is recorded only in part, the app tries again.");\n  eq(V.recIndexLine({ why: "login", files: { SENSEX: x("Sensex", null, null), BANKNIFTY: x("BankNifty", "2026-12-15", "lost") } }, F),\n    "Sensex and BankNifty are fetched every trading day from 15:50. Sensex: nothing is recorded yet. BankNifty: Tue 15 Dec is not recorded. The last try failed: there is no Zerodha login.");\n  eq(V.recIndexLine({ why: null, files: { SENSEX: { ...x("Sensex", "2026-12-18", "clean"), missed: [{ day: "2026-12-17", why: "partial" }] }, BANKNIFTY: { ...x("BankNifty", "2026-12-18", "clean"), missed: [] } } }, F),\n    "Sensex and BankNifty are fetched every trading day from 15:50. Sensex: 18 Dec is recorded whole. BankNifty: 18 Dec is recorded whole. Sensex is not whole for 17 Dec: a backtest needs a download for that day.");\n  eq([V.recIndexLine(null, F), V.recIndexLine(undefined, F), V.recIndexLine({}, F)], ["", "", ""]);\n});\nconsole.log(`\\n${pass} passed, ${fail} failed`);\n'),
    ],
    'frontend/src/pages/Backtest.jsx': [
        ('import { bb3ConfigOf, bb3Describe, isBb3Config } from "./backtest/beaconConfig";   // ── BB3_BACKTEST_20261226 ──\n',
         'import { bb3ConfigOf, bb3Describe, isBb3Config } from "./backtest/beaconConfig";   // ── BB3_BACKTEST_20261226 ──\nimport { notesCsv } from "./backtest/notesText";   // ── INDEX_RECORDER_20261229 ──\n'),
        ('    lines.push("");\n  }\n\n  // ── CBO_PARAMS_EXPORT_20260830 ── the file must SAY what produced it:\n',
         '    lines.push("");\n  }\n  lines.push(...notesCsv(diag, csvEscape));   // ── INDEX_RECORDER_20261229 ── days without candles, in words\n\n  // ── CBO_PARAMS_EXPORT_20260830 ── the file must SAY what produced it:\n'),
        ('              {resultStrategy === "BB_V3" && <BeaconLegs trades={trades} Card={Card} />}   {/* ── BB3_BACKTEST_20261226 ── */}\n              {resultStrategy === "SNX_V1" && <SphinxLegs trades={trades} Card={Card} />}   {/* ── SNX_V1_20261228 ── */}\n',
         '              {resultStrategy === "BB_V3" && <BeaconLegs trades={trades} Card={Card} diag={runDiagOf(s)} />}   {/* ── BB3_BACKTEST_20261226 ── */}\n              {resultStrategy === "SNX_V1" && <SphinxLegs trades={trades} Card={Card} diag={runDiagOf(s)} />}   {/* ── SNX_V1_20261228 ── */}\n'),
    ],
    'frontend/src/pages/backtest/BeaconBacktest.jsx': [
        ('import { fmtMoney, fmtPct, fmtPrice } from "../../components/kit/format";\n',
         'import { fmtMoney, fmtPct, fmtPrice } from "../../components/kit/format";\nimport { DataNotes } from "./DataNotes";   // ── INDEX_RECORDER_20261229 ──\n'),
        ('export function BeaconLegs({ trades, Card }) {\n',
         'export function BeaconLegs({ trades, Card, diag }) {\n'),
        ('  if (!legs.length) return null;\n',
         '  if (!legs.length) return <DataNotes diag={diag} />;\n'),
        ('    <Card style={{ marginBottom: spacing.lg }}>\n',
         '    <Card style={{ marginBottom: spacing.lg }}>\n      <DataNotes diag={diag} />\n'),
    ],
    'frontend/src/pages/backtest/RecorderPanel.jsx': [
        ('import { REC_OFF_ASK, recAlert, recCanSwitch, recLine, recMissed, recTone } from "./recorderText";\n',
         'import { REC_OFF_ASK, recAlert, recCanSwitch, recIndexLine, recLine, recMissed, recTone } from "./recorderText";\n'),
        ('      )}\n      {err && <div style={{ fontSize: 12, color: colors.loss, marginBottom: spacing.sm }}>{err}</div>}\n',
         '      )}\n      {/* ── INDEX_RECORDER_20261229 ── Sensex and BankNifty, once an evening */}\n      {h?.on && recIndexLine(st.index, F) && (\n        <div data-testid="rec-index" style={{ fontSize: 13, lineHeight: 1.5, color: colors.text.secondary, marginBottom: spacing.md }}>{recIndexLine(st.index, F)}</div>\n      )}\n      {err && <div style={{ fontSize: 12, color: colors.loss, marginBottom: spacing.sm }}>{err}</div>}\n'),
    ],
    'frontend/src/pages/backtest/SphinxBacktest.jsx': [
        ('import { Table } from "./BeaconBacktest";\n',
         'import { Table } from "./BeaconBacktest";\nimport { DataNotes } from "./DataNotes";   // ── INDEX_RECORDER_20261229 ──\n'),
        ('export function SphinxLegs({ trades, Card }) {\n',
         'export function SphinxLegs({ trades, Card, diag }) {\n'),
        ('  if (!legs.length) return null;\n',
         '  if (!legs.length) return <DataNotes diag={diag} />;\n'),
        ('    <Card style={{ marginBottom: spacing.lg }}>\n',
         '    <Card style={{ marginBottom: spacing.lg }}>\n      <DataNotes diag={diag} />\n'),
    ],
    'frontend/src/pages/backtest/recorderText.js': [
        ('\nexport const REC_OFF_ASK = {\n',
         '\n// ── INDEX_RECORDER_20261229 ── the last evening of Sensex and BankNifty (GET /api/recorder/status, "index")\nconst INDEX_DAY = { clean: "is recorded whole", partial: "is recorded only in part", lost: "is not recorded" };\nexport function recIndexLine(ix, f) {\n  if (!ix || !ix.files) return "";\n  const say = Object.values(ix.files).filter(Boolean).map((x) => (!x.day ? `${x.say}: nothing is recorded yet.`\n    : `${x.say}: ${f.fmtDay(x.day)} ${INDEX_DAY[x.quality] || INDEX_DAY.partial}${x.open && x.quality !== "clean" ? ", the app tries again" : ""}.`));\n  const gone = Object.values(ix.files).filter((x) => x?.missed?.length).map((x) => `${x.say} is not whole for ${x.missed.map((m) => f.fmtDay(m.day)).join(", ")}: a backtest needs a download for ${x.missed.length === 1 ? "that day" : "those days"}.`);\n  return ["Sensex and BankNifty are fetched every trading day from 15:50.", ...say, ...gone, ix.why ? `The last try failed: ${TRY[ix.why] || TRY.other}.` : ""].filter(Boolean).join(" ");\n}\n\nexport const REC_OFF_ASK = {\n'),
    ],
    'frontend/uitest/test_ui_recorder_switch.py': [
        ('OVER = """() => [...document.querySelectorAll(\'[data-testid=rec-check], [data-testid=rec-check] *, [data-testid=rec-missed]\')]\n',
         'OVER = """() => [...document.querySelectorAll(\'[data-testid=rec-check], [data-testid=rec-check] *, [data-testid=rec-missed], [data-testid=rec-index]\')]\n'),
        ('            "health": STATE["health"], "size_mb": 1270.0}\n',
         '            "health": STATE["health"], "size_mb": 1270.0,\n            "index": {"why": None, "files": {"SENSEX": {"say": "Sensex", "day": DAYS[0]["day"], "quality": "clean", "at": NOW, "open": False, "missed": [{"day": "2026-12-17", "why": "partial"}]},     # ── INDEX_RECORDER_20261229 ──\n                                             "BANKNIFTY": {"say": "BankNifty", "day": None, "quality": None, "at": None, "open": False, "missed": []}}}}\n'),
        ('        shot(pg, "rec-on-1440-dark")\n',
         '        shot(pg, "rec-on-1440-dark")\n        ix = pg.locator("[data-testid=rec-index]").inner_text()               # ── INDEX_RECORDER_20261229 ──\n        check("TC-REC-0254", ix.startswith("Sensex and BankNifty are fetched every trading day from 15:50. Sensex: ") and " is recorded whole. BankNifty: nothing is recorded yet. Sensex is not whole for " in ix and "a backtest needs a download for that day." in ix,\n              "the card says what was last recorded of Sensex and BankNifty", ix)\n'),
    ],
    'frontend/uitest/test_ui_snx.py': [
        ('import socket\n',
         'import socket\nimport sqlite3\n'),
        ('\n        print("Widths, themes and the standard licence")\n',
         '\n        print("Days without candles")                                      # ── INDEX_RECORDER_20261229 ──\n        c = sqlite3.connect(APP_HOME / "backtest" / "corpus" / "BANKNIFTY.db")\n        for d in DAYS[-3:]:\n            c.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND grp_id<>(SELECT grp_id FROM bt_groups WHERE instrument_type=\'SPOT\')", (FX.t915(d) - 600, FX.t915(d) + 86400 - 600 * 60))\n        c.commit(), c.close()\n        pg = open_page(b, 1440, 1000, "dark")\n        run_now(pg)\n        note = pg.locator("[data-run-notes]").inner_text()\n        check("TC-SPHUI-0110", "Some market data is missing." in note and "BankNifty candles are missing for 21, 22 and 23 Aug 2024. The range break was judged on two indexes instead of three" in note\n              and "Download them on Backtest, Backfill." in note, "the result names the days without BankNifty candles and says what the run did", note)\n        with pg.expect_download() as dl:\n            pg.get_by_role("button", name=re.compile("Download CSV")).first.click()\n        csv = open(dl.value.path(), encoding="utf-8").read()\n        check("TC-SPHUI-0111", "DATA NOTES\\n\\"BankNifty candles are missing for 21, 22 and 23 Aug 2024." in csv, "the CSV of the run says the same", csv[:900])\n        for w, theme in ((1440, "dark"), (1100, "light"), (390, "dark")):\n            pg.set_viewport_size({"width": w, "height": 900})\n            pg.evaluate("t => document.documentElement.setAttribute(\'data-theme\', t)", theme)\n            pg.wait_for_timeout(400)\n            box = pg.locator("[data-run-notes]").bounding_box()\n            check("TC-SPHUI-0112", box["x"] >= 0 and box["x"] + box["width"] <= w + 1 and pg.errors == [], f"{w} px: the box stays on the page", (box, pg.errors))\n            if SHOTS:\n                pg.locator("[data-run-notes]").scroll_into_view_if_needed()\n                pg.screenshot(path=os.path.join(SHOTS, f"snx-notes-{w}.png"))\n        pg.context.close()\n\n        print("Widths, themes and the standard licence")\n'),
    ],
}
NEW = {
    'backend/app/backtest/bb3/test_bb3_recorded.py': r'''#!/usr/bin/env python3
# backend/app/backtest/bb3/test_bb3_recorded.py — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) TC-BB3-0185…0190
#
# BB_V3 "Beacon" over days the BankNifty download does not have: read from what this computer recorded, or said in words.
# The made-up market of fixture_bnf.py. Throw-away folder; no network; no broker.
#
#   python3 backend/app/backtest/bb3/test_bb3_recorded.py
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="bb3_rec_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

from app.backtest.bb3 import backtest_bb3_runner as RUN                  # noqa: E402
from app.backtest.bb3.fixture_bnf import market, t0                      # noqa: E402
from app.backtest.util import index_days as ID                           # noqa: E402
from app.recorder import rec_db as RD                                    # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:700]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


def folder(name):
    f = TMP / name
    (f / "corpus").mkdir(parents=True)
    sqlite3.connect(f / "backtest.db").close()
    return f


FULL = folder("full")
_, DAYS = market(str(FULL / "corpus" / "BANKNIFTY.db"))
OUT = DAYS[-6:]
cx = sqlite3.connect(FULL / "corpus" / "BANKNIFTY.db")                   # the numbers a download gives its contracts
cx.execute("UPDATE bt_contracts SET instrument_token = instrument_token + 9000000000")
cx.commit(), cx.close()


def run(f, a=2, b=-1):
    r = RUN.run_bb3_backtest(db_path=str(f / "backtest.db"), strategy_id="BB_V3", underlying="BANKNIFTY", date_from=DAYS[a], date_to=DAYS[b])
    assert not r.get("aborted"), r.get("reason")
    return r


def without(name, days, options_only=False):
    f = folder(name)
    shutil.copy(FULL / "corpus" / "BANKNIFTY.db", f / "corpus" / "BANKNIFTY.db")
    c, out = sqlite3.connect(f / "corpus" / "BANKNIFTY.db"), []
    for d in days:
        out += c.execute(f"SELECT {RD.COLS} FROM backtest_candles_1m WHERE ts>=? AND ts<?", (t0(d), t0(d) + 86400)).fetchall()
        c.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<?" + (" AND grp_id<>1" if options_only else ""), (t0(d), t0(d) + 86400))
    c.commit(), c.close()
    # what Kite gives stands at its own minute: the download's index of most days stands a minute early
    early = {d for d in days if any(r[1] < t0(d) + 555 * 60 for r in out if r[4] == "SPOT" and t0(d) <= r[1] < t0(d) + 86400)}
    fix = [(*r[:1], r[1] + 60 * (r[4] == "SPOT" and any(t0(d) <= r[1] < t0(d) + 86400 for d in early)), *r[2:]) for r in out]
    return f, fix


def record(f, rows, days, quality="clean"):
    c = RD.connect(f / "recorder" / "BANKNIFTY.db")
    RD.write_candles(c, rows)
    for d in days:
        c.execute("INSERT OR REPLACE INTO day_status (day, quality, final_at) VALUES (?,?,1)", (d.isoformat(), quality))
    c.commit(), c.close()


KEY = lambda t: (t.leg, t.entry_ts, t.exit_ts, t.entry_price, t.exit_price, t.tradingsymbol, t.exit_reason, t.net_pnl, t.condition)     # noqa: E731
keys = lambda r: [KEY(t) for t in r["trades"]]                           # noqa: E731
notes = lambda r: r["summary"]["diag_bb3"].get("data_notes")             # noqa: E731

base = run(FULL)
T = keys(base)
print(f"  {len(T)} trades")
f1, rows = without("whole", OUT)
gone = run(f1)
record(f1, rows, OUT)
got = run(f1)
f2 = folder("both")
shutil.copy(FULL / "corpus" / "BANKNIFTY.db", f2 / "corpus" / "BANKNIFTY.db")
record(f2, [(*r[:7], r[7] * 2, r[8] * 2, r[9] * 2, r[10] * 2, *r[11:]) for r in rows], OUT)
both = run(f2)
check("TC-BB3-0185", "days the download does not have are read from what this computer recorded whole, with the same trades to the paisa; the download goes first when both have a day",
      keys(got) == T and got["summary"]["diag_bb3"]["days_recorded"] == 6 and keys(gone) != T and keys(both) == T and "days_recorded" not in both["summary"]["diag_bb3"] and notes(got) is None,
      (len(T), len(got["trades"]), got["summary"]["diag_bb3"], notes(got)))
f3, rows3 = without("part", OUT)
record(f3, rows3, OUT, "partial")
part, (f4, _) = run(f3), without("bare", OUT, options_only=True)
bare = run(f4)
want = [f"BankNifty option candles are missing for {ID.days_words([d for d in OUT if d.isoformat() not in RUN.WRONG_CONTRACT_DAYS])}: no trade could be made on these days. Download them on Backtest, Backfill."]
check("TC-BB3-0186", "of a day recorded only in part the index is used, its options are not; the run names the days without options",
      keys(part) == keys(bare) != T and notes(part) == notes(bare) == want, (notes(part), notes(bare)))
check("TC-BB3-0187", "a run whose days are all there says nothing", notes(base) is None and "days_recorded" not in base["summary"]["diag_bb3"], notes(base))

S = lambda d, e="x": {"date": d, "expiry": e}                            # noqa: E731
real = ID.finished_sessions
ID.finished_sessions = lambda a, b: real(a, b, datetime(2026, 12, 29, 18, 0, tzinfo=ID.IST))
ses = [S(date(2026, 12, 22)), S(date(2026, 12, 23)), S(date(2026, 12, 24))]
a = RUN._notes(ses, ses, date(2026, 12, 22), date(2026, 12, 31), [date(2026, 12, 24)])
b = RUN._notes(ses, ses[:2], date(2026, 12, 22), date(2026, 12, 23), [])
holes = [S(date(2026, 12, d)) for d in (21, 23, 24)]
RUN._sold_in(holes)
c = [s.get("sold_in") for s in holes]
ID.finished_sessions = real
check("TC-BB3-0188", "days that are not stored at all are named by the exchange's calendar (25 Dec 2026 is a holiday, 30 Dec has not been), a weekend call that was asked for and cannot be sold is said to be left out, and each session knows the next one when that is not stored",
      a == ["BankNifty candles are missing for 28 and 29 Dec 2026: these days were not tested, and the signals of the days after can differ from live. Download them on Backtest, Backfill.",
            "Beacon asked for a weekend call on 24 Dec 2026. It is left out: the session it would be sold in is not stored."] and b == [] and c == [date(2026, 12, 22), None, date(2026, 12, 28)], (a, b, c))

day_of = lambda ts: datetime.fromtimestamp(ts, ID.IST).date()             # noqa: E731
wk = [(day_of(t[1]), day_of(t[2])) for t in T if t[0] == "weekend"]
d0, d1 = wk[0]
f5, _ = without("weekend_end", [d for d in DAYS if d > d0])
ends = run(f5, b=DAYS.index(d0))
f6, _ = without("weekend_hole", [d1])
real, ID.finished_sessions = ID.finished_sessions, lambda a, b: [d for d in DAYS if a <= d <= b]      # the calendar of the made-up market
hole = run(f6)
ID.finished_sessions = real
said = f"Beacon asked for a weekend call on {ID.days_words([d0])}. It is left out: the session it would be sold in is not stored."
check("TC-BB3-0189", "the session a weekend call is sold in is not stored: the call is left out and named, at the end of the history and in the middle of it; it is never sold a session late",
      notes(ends) == [said] and said in notes(hole) and [t for t in keys(hole) if t[0] == "weekend" and day_of(t[1]) == d0] == []
      and all(DAYS.index(day_of(t[2])) == DAYS.index(day_of(t[1])) + 1 for t in keys(hole) if t[0] == "weekend"), (wk, notes(ends), notes(hole)))
f7, r7 = without("cut", OUT)
near = {d: sorted({r[5] for r in r7 if r[4] != "SPOT" and 0 <= r[1] - t0(d) < 86400})[10:14] for d in OUT}
c7 = sqlite3.connect(f7 / "corpus" / "BANKNIFTY.db")
RD.write_candles(c7, [r for r in r7 if r[4] == "SPOT" or r[5] in near[day_of(r[1])]])
c7.commit(), c7.close()
thin = run(f7)
record(f7, r7, OUT)
fixed = run(f7)
check("TC-BB3-0190", "a download with only four strikes of a day does not win over the day this computer recorded whole", keys(fixed) == T != keys(thin) and fixed["summary"]["diag_bb3"].get("days_recorded") == 6, (keys(fixed) == T, keys(thin) == T))

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
''',
    'backend/app/backtest/snx/test_snx_recorded.py': r'''#!/usr/bin/env python3
# backend/app/backtest/snx/test_snx_recorded.py — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) TC-SPH-0430…0438, 0441…0445
#
# SNX_V1 "Sphinx" over days the Sensex and BankNifty downloads do not have: read from what this computer recorded, or judged
# with what the app itself saw, or said in words. The made-up market of fixture_snx.py; the days are moved out of the
# download into recorder files written by the recorder's own writer. Throw-away folder; no network; no broker.
#
#   python3 backend/app/backtest/snx/test_snx_recorded.py
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="snx_rec_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

from app.backtest.snx import backtest_snx_runner as RUN                  # noqa: E402
from app.backtest.snx import fixture_snx as FX                           # noqa: E402
from app.backtest.snx import sphinx_data as SD                           # noqa: E402
from app.backtest.util import day_source as DS                           # noqa: E402
from app.backtest.util import index_days as ID                           # noqa: E402
from app.engine.snx_v1 import sphinx_lines as SL                         # noqa: E402
from app.recorder import rec_db as RD                                    # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:900]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


DS.WHOLE_SIDE = 10                        # the made-up market has 12 strikes on a quiet day, a real download 21 and more
BT = TMP / "bt"
M = FX.market(BT)
SD.NIFTY_EARLY_DAYS, SD.RECORDER_FROM, SD.NOT_MONTHLY = M["early"], FX.REC_FROM, frozenset((FX.BAD_MONTHLY,))
DAYS = [d for d in FX.sessions() if d != FX.SHORT]
FILES = {"S": "SENSEX", "B": "BANKNIFTY"}


def run(folder, a=0, b=-1, **o):
    r = RUN.run_snx_backtest(db_path=str(folder / "backtest.db"), strategy_id="SNX_V1", underlying="SENSEX", date_from=DAYS[a], date_to=DAYS[b], config_override=o)
    assert not r.get("aborted"), r.get("reason")
    return r


KEY = lambda t: (t.leg, t.entry_ts, t.exit_ts, t.tradingsymbol, t.exit_reason, t.net_pnl, t.condition)     # noqa: E731
keys = lambda r: [KEY(t) for t in r["trades"]]                           # noqa: E731
notes = lambda r: r["summary"]["diag_snx"].get("data_notes", [])         # noqa: E731


def copy(name):
    to = TMP / name
    for f in ("backtest.db", "corpus/SENSEX.db", "corpus/BANKNIFTY.db", "recorder/NIFTY.db"):
        (to / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(BT / f, to / f)
    return to


def take_out(folder, ix, days, only=None):
    """Those days leave the download. -> the candles, as the recorder writes them."""
    c, out = sqlite3.connect(folder / "corpus" / f"{FILES[ix]}.db"), []
    for d in days:
        lo = FX.t915(d) - 9 * 3600
        out += c.execute(f"SELECT {RD.COLS} FROM backtest_candles_1m WHERE ts>=? AND ts<?" + (" AND instrument_type<>'SPOT'" if only == "options" else ""), (lo, lo + 86400)).fetchall()
        c.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<?" + (" AND grp_id<>(SELECT grp_id FROM bt_groups WHERE instrument_type='SPOT')" if only == "options" else ""), (lo, lo + 86400))
    # an expiry the download has not one candle of is not in it at all
    c.execute("DELETE FROM bt_contracts WHERE grp_id NOT IN (SELECT DISTINCT grp_id FROM bt_c1m)")
    c.execute("DELETE FROM bt_groups WHERE grp_id NOT IN (SELECT DISTINCT grp_id FROM bt_c1m)")
    c.commit(), c.close()
    return [tuple(r) for r in out]


def record(folder, ix, rows, days, quality="clean"):
    c = RD.connect(folder / "recorder" / f"{FILES[ix]}.db")
    RD.write_candles(c, rows)
    for d in days:
        c.execute("INSERT OR REPLACE INTO day_status (day, quality, final_at) VALUES (?,?,1)", (d.isoformat(), quality))
    c.commit(), c.close()


base = run(BT)
T, S0 = keys(base), base["summary"]
print(f"  {len(T)} trades")
B_OUT, S_OUT = DAYS[-6:], DAYS[-3:]

print("── recorded by this computer ──")
F1 = copy("whole")
rows = {ix: take_out(F1, ix, o) for ix, o in (("B", B_OUT), ("S", S_OUT))}
gone = run(F1)
for ix, o in (("B", B_OUT), ("S", S_OUT)):
    record(F1, ix, rows[ix], o)
whole = run(F1)
dg = whole["summary"]["diag_snx"]
same = {k: v for k, v in S0.items() if k != "diag_snx"} == {k: v for k, v in whole["summary"].items() if k != "diag_snx"}
check("TC-SPH-0430", "days the download does not have are read from what this computer recorded whole: every trade and every figure as from the download, and the run counts the days",
      keys(whole) == T and same and dg["days_recorded_banknifty"] == 6 and dg["days_recorded_sensex"] == 3 and keys(gone) != T and "days_recorded_sensex" not in S0["diag_snx"]
      and [n for n in notes(whole) if "missing" in n] == [], (len(T), len(whole["trades"]), dg.get("days_recorded_banknifty"), dg.get("days_recorded_sensex"), notes(whole)))

F2 = copy("both")
bad = [(*r[:7], r[7] * 3, r[8] * 3, r[9] * 3, r[10] * 3, *r[11:]) for r in rows["B"]]
record(F2, "B", bad, B_OUT)
both = run(F2)
back = copy("later")
rb = take_out(back, "B", B_OUT)
record(back, "B", rb, B_OUT)
run(back)
shutil.copy(BT / "corpus" / "BANKNIFTY.db", back / "corpus" / "BANKNIFTY.db")
later = run(back)
check("TC-SPH-0431", "the download goes first, one source a day: a recorded day is not looked at once the day is downloaded, and its option chain is then read again",
      keys(both) == T and "days_recorded_banknifty" not in both["summary"]["diag_snx"] and keys(later) == T and later["summary"]["diag_snx"]["chains_read_now"] == 6,
      (keys(both) == T, later["summary"]["diag_snx"]["chains_read_now"]))

F3 = copy("part")
r3 = take_out(F3, "B", B_OUT)
record(F3, "B", r3, B_OUT, quality="partial")
part = run(F3)
F4 = copy("chain_only")
take_out(F4, "B", B_OUT, only="options")
chain_only = run(F4)
check("TC-SPH-0432", "of a day recorded only in part the options are not used, its index is: the run is the one a download without that day's options gives",
      keys(part) == keys(chain_only) and "days_recorded_banknifty" not in part["summary"]["diag_snx"] and part["summary"]["diag_snx"]["days_no_banknifty_chain"] == chain_only["summary"]["diag_snx"]["days_no_banknifty_chain"]
      and part["summary"]["diag_snx"]["days_no_banknifty_chain"] == S0["diag_snx"].get("days_no_banknifty_chain", 0) + 6, (len(part["trades"]), len(chain_only["trades"]), part["summary"]["diag_snx"]))

print("── candles that are nowhere ──")
words = ID.days_words(B_OUT)
n = [x for x in notes(chain_only) if x.startswith("BankNifty")]
check("TC-SPH-0433", "BankNifty options missing: the run names the days and says that the range break was judged on two indexes",
      n == [f"BankNifty candles are missing for {words}. The range break was judged on two indexes instead of three, so these days can differ from live. Download them on Backtest, Backfill."], notes(chain_only))

F5 = copy("live")
take_out(F5, "B", B_OUT, only="options")
kept, seen = SL.LinesStore(BT / SL.FILE_NAME), SL.LinesStore(F5 / SL.FILE_NAME)
for d in B_OUT:
    x = kept.get("B", d)
    seen.put("B", d, x, expiry=x["expiry"], src="live")
lv = run(F5)
n = [x for x in notes(lv) if x.startswith("BankNifty")]
check("TC-SPH-0434", "BankNifty options missing, but the app ran on those days: the range break takes the readings the app kept, the trades are those of the full history, and the run counts and says it",
      keys(lv) == T and lv["summary"]["diag_snx"]["days_gauge_seen_by_app_banknifty"] == 6 and seen.get("B", B_OUT[0])["src"] == "live"
      and n == [f"BankNifty candles are missing for {words}. The range break used what the app itself had read while it ran. Download them on Backtest, Backfill."], (keys(lv) == T, notes(lv)))
seen.drop("B", B_OUT[-1])
half = notes(run(F5))
kept.close(), seen.close()
check("TC-SPH-0435", "the app ran on some of the days only: both groups are named",
      any(f"judged on two indexes instead of three on {ID.days_words(B_OUT[-1:])}, so this day can differ from live. The range break used what the app itself had read while it ran on {ID.days_words(B_OUT[:-1])}." in x for x in half), half)

F6 = copy("index")
take_out(F6, "B", B_OUT[:1])
ix1 = notes(run(F6))
off = notes(run(F6, break_on=False, evening_on=False, weekend_on=False))
check("TC-SPH-0436", "one BankNifty day missing with its index: the days after it miss the usual day range, and the evening trade is named as well; with only the morning trade on nothing depends on it and nothing is said",
      any(x.startswith(f"BankNifty candles are missing for {ID.days_words(B_OUT[:1])}. The range break was judged on two indexes instead of three, so this day and the days after can differ from live. "
                       "The weekend and evening trade was judged without BankNifty as well.") for x in ix1) and off == [], (ix1, off))

F7 = copy("sensex")
take_out(F7, "S", [DAYS[-2]])
sx = run(F7)
check("TC-SPH-0437", "a Sensex day missing that the other two indexes have: named as not tested",
      any(x == f"Sensex candles are missing for {ID.days_words([DAYS[-2]])}: this day was not tested, and the days after can differ from live. Download them on Backtest, Backfill." for x in notes(sx)), notes(sx))

print("── the words ──")
mid = run(BT, b=-2)
D = date
check("TC-SPH-0438", "a run whose days are all there says nothing, also when it ends on the last stored day and no trade was asked for on that evening; days are written as people write them",
      "data_notes" not in mid["summary"]["diag_snx"] and "data_notes" not in S0["diag_snx"]
      and ID.days_words([D(2026, 12, 29), D(2026, 12, 28)]) == "28 and 29 Dec 2026" and ID.days_words([D(2026, 12, 31), D(2027, 1, 1)]) == "31 Dec 2026 and 1 Jan 2027"
      and ID.days_words([D(2026, 11, 30), D(2026, 12, 1), D(2026, 12, 2)]) == "30 Nov, 1 and 2 Dec 2026"
      and ID.days_words([D(2026, 12, i) for i in range(1, 20)]) == "1, 2, 3, 4, 5, 6, 7, 8, 9, 10 Dec 2026 and 9 more days up to 19 Dec 2026"
      and ID.finished_sessions(D(2026, 12, 24), D(2026, 12, 31), datetime(2026, 12, 29, 15, 29, tzinfo=ID.IST)) == [D(2026, 12, 24), D(2026, 12, 28)]
      and ID.finished_sessions(D(2025, 12, 24), D(2026, 1, 2), datetime(2026, 12, 29, 15, 30, tzinfo=ID.IST)) == [D(2026, 1, 1), D(2026, 1, 2)],
      (notes(mid), notes(base), ID.days_words([D(2026, 12, i) for i in range(1, 20)])))

print("── the evening before a missing day ──")
day_of = lambda ts: datetime.fromtimestamp(ts, ID.IST).date()             # noqa: E731
NIGHT = [(day_of(t[1]), day_of(t[2])) for t in T if t[0] in ("weekend", "evening")]
asked = lambda d: f"Sphinx asked for a trade on the evening of {ID.days_words([d])}. It is left out: the session it would be sold in is not stored."     # noqa: E731
d0, d1 = NIGHT[-1]
F8 = copy("ends")
take_out(F8, "S", [d for d in DAYS if d > d0])
ends = run(F8, b=DAYS.index(d0))
check("TC-SPH-0441", "the last stored day, and the rules asked for a trade on its evening: the run names the evening; the other trades are the same",
      notes(ends) == [asked(d0)] and keys(ends) == [k for k in T if day_of(k[1]) <= d0 and day_of(k[2]) <= d0], (d0, notes(ends), len(ends["trades"])))
wrong, said = [], []
for n, hide in enumerate([d1, *DAYS[9:15]]):
    f = copy(f"hide{n}")
    take_out(f, "S", [hide])
    r = run(f)
    wrong += [(hide, k) for k in keys(r) if k[0] in ("weekend", "evening") and DAYS.index(day_of(k[2])) != DAYS.index(day_of(k[1])) + 1]
    said.append((hide in [b for _, b in NIGHT], any(x == asked(DAYS[DAYS.index(hide) - 1]) for x in notes(r))))
    shutil.rmtree(f)
check("TC-SPH-0442", "a Sensex day missing in the middle: no option is sold a session late and no weekend trade is made up over the hole; an evening trade that was to be sold that day is named",
      wrong == [] and said[0] == (True, True) and all(s for real, s in said if real), (wrong, said))

print("── a download that was cut off ──")
F9 = copy("cut")
r9 = take_out(F9, "B", B_OUT)
near = {d: sorted({r[5] for r in r9 if r[4] != "SPOT" and 0 <= r[1] - FX.t915(d) < 30000})[5:9] for d in B_OUT}
cw = sqlite3.connect(F9 / "corpus" / "BANKNIFTY.db")
RD.write_candles(cw, [r for r in r9 if r[4] == "SPOT" or r[5] in near[day_of(r[1])]])
cw.commit(), cw.close()
thin = run(F9)
record(F9, "B", r9, B_OUT)
fixed = run(F9)
check("TC-SPH-0443", "a download with only four strikes of a day does not win over the day this computer recorded whole: the trades of the full history",
      keys(fixed) == T and fixed["summary"]["diag_snx"].get("days_recorded_banknifty") == 6 and keys(thin) != T, (keys(fixed) == T, keys(thin) == T, fixed["summary"]["diag_snx"].get("days_recorded_banknifty")))

print("── days before the run ──")
k = len(DAYS) - 6
F10, early = copy("before"), DAYS[k - 4:k - 2]
take_out(F10, "B", early, only="options")
bf, w = notes(run(F10, a=k)), ID.days_words(early)
kept, seen = SL.LinesStore(BT / SL.FILE_NAME), SL.LinesStore(F10 / SL.FILE_NAME)
for d in early:
    x = kept.get("B", d)
    seen.put("B", d, x, expiry=x["expiry"], src="live")
kept.close(), seen.close()
r10 = run(F10, a=k)
check("TC-SPH-0444", "BankNifty options missing on days just before the run: named, with what it means for the first trades; with the app's own readings the run says that it used them, and counts them",
      bf == [f"BankNifty candles are missing for {w}, before the first day of this run. Sphinx compares each day with the sessions before it, so the first trades of this run can differ from live. Download them on Backtest, Backfill."]
      and notes(r10) == [f"BankNifty candles are missing for {w}, before the first day of this run. The range break used what the app itself had read while it ran. Download them on Backtest, Backfill."]
      and r10["summary"]["diag_snx"]["days_gauge_seen_by_app_banknifty"] == 2 and notes(run(F10, a=k, break_on=False)) == [], (bf, notes(r10)))
F11 = copy("before_s")
take_out(F11, "S", DAYS[k - 3:k - 2])
bs = notes(run(F11, a=k))
check("TC-SPH-0445", "a Sensex day missing just before the run is named as well, and a run without such days before it says nothing",
      bs == [f"Sensex candles are missing for {ID.days_words(DAYS[k - 3:k - 2])}, before the first day of this run. Sphinx compares each day with the sessions before it, so the first trades of this run can differ from live. Download them on Backtest, Backfill."]
      and notes(run(BT, a=k)) == [], bs)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
''',
    'backend/app/backtest/util/index_days.py': r'''# backend/app/backtest/util/index_days.py
#
# ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) which recorded Sensex / BankNifty days a backtest may read, and the words
# a run says about days whose candles are not stored. Used by the Sphinx and the Beacon runner.
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, List, Optional, Set

from app.backtest.util.day_source import open_ro

IST = timezone(timedelta(hours=5, minutes=30))
CALENDAR_FROM = date(2026, 1, 1)          # the app's list of holidays starts here: before it a weekday without candles proves nothing
NAMED = 10                                # so many days are named one by one


def recorded_path(db_path, underlying: str) -> Path:
    """recorder/<UNDERLYING>.db beside the db_path of a run."""
    return Path(str(db_path)).parent / "recorder" / f"{underlying}.db"


def whole_days(path) -> Set[str]:
    """The days (ISO) a recorder file holds whole; empty without the file. Never raises."""
    try:
        if not Path(path).is_file():
            return set()
        c = open_ro(path)
        try:
            return {str(r[0]) for r in c.execute("SELECT day FROM day_status WHERE quality='clean'")}
        finally:
            c.close()
    except Exception:
        return set()


def finished_sessions(d0: date, d1: date, now: Optional[datetime] = None) -> List[date]:
    """The exchange's trading days from d0 to d1 that are over (today from 15:30 on), as far back as the calendar goes."""
    from app.utils.market_hours import is_trading_day
    now = now or datetime.now(IST)
    last = min(d1, now.date() if now.hour * 60 + now.minute >= 930 else now.date() - timedelta(days=1))
    d, out = max(d0, CALENDAR_FROM), []
    while d <= last:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def and_list(words: List[str]) -> str:
    return " and ".join([", ".join(words[:-1])] * (len(words) > 1) + words[-1:])


def days_words(days: Iterable[date]) -> str:
    """"28 and 29 Dec 2026", "31 Dec 2026 and 1 Jan 2027"; of many days the first ones, how many more, and the last."""
    ds = sorted(set(days))
    more, last = len(ds) - NAMED, ds[-1] if ds else None
    if more > 1:
        ds = ds[:NAMED]
    out = []
    for i, d in enumerate(ds):
        nxt = ds[i + 1] if i + 1 < len(ds) else None
        same_year = nxt is not None and nxt.year == d.year
        out.append(str(d.day) + ("" if same_year and nxt.month == d.month else d.strftime(" %b")) + ("" if same_year else d.strftime(" %Y")))   # ui-ok: the run's own words, also in the CSV
    s = and_list(out)
    return s if more <= 1 else ", ".join(out) + f" and {more} more days up to {last.day} {last.strftime('%b %Y')}"   # ui-ok: the same


GET_THEM = "Download them on Backtest, Backfill."


def these(days: Iterable[date]) -> str:
    return "this day" if len(set(days)) == 1 else "these days"
''',
    'backend/app/recorder/rec_index.py': r'''# backend/app/recorder/rec_index.py
#
# ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) the Sensex and BankNifty candles of the day, kept every trading evening.
"""Why: a Sphinx or Beacon backtest over the last days reads Sensex and BankNifty from the Dhan downloads, which are made by
hand. On 28 and 29 Dec 2026 BankNifty was not there, the range break was judged on two indexes instead of three, and the
backtest bought at 13:02 what the live engine had bought at 12:15. Kite has these candles until the contract expires.

WHAT   the index and the options of the nearest expiry (Sensex weekly, BankNifty monthly), calls and puts, from 16 strikes under
       the day's low to 16 over its high, and every contract of the two that a strategy of this app held that day: 1-minute
       candles with open interest, the index 09:15..15:29, options to 15:44 (15:29 when they expire that day).
WHERE  recorder/SENSEX.db and recorder/BANKNIFTY.db beside NIFTY.db, the same tables (rec_db.py). corpus/*.db is only read.
WHEN   on the recorder's worker, after the NIFTY pass (so never two pulls at once, one pace for all): from 15:50 on a trading
       day, before 08:55, or on a day without trading. Never in market hours, also not when a long pull runs into them.
       A day that did not come whole is tried again every 20 minutes, TRIES times; a try that did not reach Kite does not count.
       Missed days of the last 14 are fetched too, unless the download has them. While today is not whole the Mac stays awake
       for all the tries. A day given up as incomplete is told to the owner on Telegram once and stays on the card (watch, status).
WHO    whoever records NIFTY: rec_jobs.active() (admin licence, switched on, not a server).

A day is whole ("clean" in day_status) when the index is there from 09:15 to 15:29, the list of contracts of that day is
known, every contract was answered, none had expired (a trade left open in the app in a contract that expired before that day does
not count), and the strikes around the money have candles. Readers take the options
of whole days only (backtest/util/index_days.py); a download of the same day goes before it."""
from __future__ import annotations

import json
import math
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.recorder import rec_db as RD
from app.recorder import rec_pull as RP

FENCE = "INDEX_RECORDER_20261229"
SPEC = {"SENSEX": {"token": 265, "exch": "BFO", "step": 100, "say": "Sensex", "monthly": False},
        "BANKNIFTY": {"token": 260105, "exch": "NFO", "step": 100, "say": "BankNifty", "monthly": True}}
STRIKES = 16                             # each side of the day's range
FROM_MIN, UNTIL_MIN = 15 * 60 + 50, 8 * 60 + 55      # on a trading day Kite is asked from ... and until ...
OPT_CLOSE_MIN = 15 * 60 + 45
TRIES, RETRY_S = 5, 20 * 60
AWAKE_RETRY = 17 * 60 + 25               # while today is not whole the Mac stays awake for all the tries (rec_jobs.AWAKE_FOR_INDEX: the first)
DAYS_BACK, CATCHUP_PER_PASS = 14, 3
LIST_DAYS = 10                           # a contract list this many days old still names the day's contracts
INDEX_WHOLE = 370                        # of 375 index minutes, the first and the last among them


ALERTED_KEY, FROM_KEY = "missed_alerted", "watched_from"      # meta: the days told on Telegram; the first day this computer recorded this index


class _State:
    last_error: Optional[str] = None
    last_try = 0
    awake_day: Optional[date] = None


STATE = _State()


# ---------------------------------------------------------------- where, and what is there
def path_for(underlying: str, main_path=None) -> Path:
    """recorder/<UNDERLYING>.db beside a backtest.db (None = the app's own)."""
    return RD.db_path_for(main_path or RD.main_db_path()).with_name(f"{underlying.upper()}.db")


def whole_days(underlying: str, main_path=None) -> set:
    """The days (ISO) this computer recorded whole. Read-only, never raises."""
    from app.backtest.util import index_days as ID
    return ID.whole_days(path_for(underlying, main_path))


def corpus_has(underlying: str, day: date, main_path=None) -> bool:
    """Does the Dhan download hold this day whole (index and options)? Read-only, never raises."""
    from app.backtest.util import day_source as DS
    main = Path(str(main_path or RD.main_db_path()))
    p = main if underlying == RD.UNDERLYING else main.parent / "corpus" / f"{underlying}.db"
    try:
        if not p.is_file():
            return False
        if not DS.spot_days_held([p], day.isoformat(), day.isoformat(), underlying):
            return False
        c = DS.open_ro(p)
        try:
            return DS.dhan_chain_whole(c, day.isoformat(), underlying)
        finally:
            c.close()
    except Exception:
        return False


def day_ready(underlying: str, day) -> bool:
    """Can a backtest on this computer read this day whole: downloaded, or recorded whole? SENSEX, BANKNIFTY or NIFTY."""
    und = str(underlying).upper()
    d = date.fromisoformat(day[:10]) if isinstance(day, str) else day
    return d.isoformat() in whole_days(und) or corpus_has(und, d)


# ---------------------------------------------------------------- the contracts of a day
class Lists:
    """The contract lists, read once for a pass."""

    def __init__(self):
        self._df, self._rows = None, {}

    def now(self, und: str) -> List[dict]:
        if self._df is None:
            from app.fetcher.zerodha_instruments import load_instruments_df
            self._df = load_instruments_df()
        return RP._rows_from_df(self._df, und, SPEC[und]["exch"])

    def kept(self, und: str, d: date) -> Tuple[Optional[date], List[dict]]:
        """The newest kept list of day d or of up to LIST_DAYS before it. -> (its day, rows), (None, []) without one."""
        for n in range(LIST_DAYS + 1):
            x = d - timedelta(days=n)
            p = RP._snapshot_dir() / f"{SPEC[und]['exch']}_{x.isoformat()}.csv"
            if (und, x) not in self._rows and p.exists():
                import pandas as pd
                self._rows[(und, x)] = RP._rows_from_df(pd.read_csv(p), und, SPEC[und]["exch"])
            if self._rows.get((und, x)):
                return x, self._rows[(und, x)]
        return None, []


def contracts_of(und: str, d: date, today: date, lists: Lists) -> Tuple[List[dict], Optional[str], List[str]]:
    """-> (contracts that existed on day d and had not expired, the expiry the strategies trade that day, notes). The notes
    are empty only when the list is known to be that day's: an expired contract is in no list of today."""
    notes: List[str] = []
    try:
        cur = lists.now(und)
    except Exception as e:
        cur = []
        notes.append(f"the contract list cannot be read ({type(e).__name__})")
    try:
        _, kept = lists.kept(und, d)
    except Exception:
        kept = []
    if d < today and not kept:
        notes.append("no contract list of that day was kept")
    by = {}
    for r in kept + cur:
        if r["expiry"] >= d.isoformat():
            by.setdefault(r["token"], r)
    exps = sorted({r["expiry"] for r in by.values()})
    if not exps:
        return [], None, notes or ["no contract in the list"]
    e = max(x for x in exps if x[:7] == exps[0][:7]) if SPEC[und]["monthly"] else exps[0]
    return list(by.values()), e, notes


def band(rows: List[dict], expiry: str, lo: float, hi: float, step: int) -> List[dict]:
    a, b = (math.floor(lo / step) - STRIKES) * step, (math.ceil(hi / step) + STRIKES) * step
    return [dict(r, kind="near") for r in rows if r["expiry"] == expiry and a <= r["strike"] <= b]


# ---------------------------------------------------------------- one day of one index
def allowed(ts: int) -> bool:
    """May Kite be asked now? Never between 08:55 and 15:50 of a trading day."""
    from app.recorder import rec_jobs as RJ
    return not (RJ.is_trading_day(RP.ist_date(ts)) and UNTIL_MIN <= RP.mod_of(ts) < FROM_MIN)


def _write(conn, und: str, inst: dict, rows: list, lo: int, hi: int) -> int:
    out = []
    for r in rows or []:
        ts = RP._epoch(r)
        try:
            if ts is None or ts % 60 or not lo <= ts <= hi:
                continue
            out.append((int(inst["token"]), ts, und, inst["tradingsymbol"], inst["instrument_type"], float(inst.get("strike") or 0.0),
                        inst.get("expiry") or "", float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
                        int(r.get("volume") or 0), int(r.get("oi") or 0)))
        except Exception:
            continue
    if out:
        RD.write_candles(conn, out)
        conn.commit()
    return len(out)


def _index(conn, token: int, d: date) -> Tuple[int, Optional[int], Optional[int], float, float]:
    """(candles, first, last minute start, low, high) of the index on a day."""
    ds = RP.day_start(d)
    n, a, b, lo, hi = conn.execute("SELECT COUNT(*), MIN(ts), MAX(ts), MIN(low), MAX(high) FROM main.backtest_candles_1m WHERE instrument_token=? "
                                   "AND ts>=? AND ts<?", (token, ds, ds + 86400)).fetchone()
    return int(n or 0), a, b, float(lo or 0), float(hi or 0)


def _index_whole(ix: tuple, first: int, end: int) -> bool:
    return ix[0] >= INDEX_WHOLE and ix[1] == first and ix[2] == end


def pull_day(conn, kite, und: str, d: date, *, now: Optional[int] = None, lists: Optional[Lists] = None) -> dict:
    """Ask Kite for everything of day d that is not there yet, and grade the day. Never raises on a Kite error."""
    now = RP.now_ts() if now is None else int(now)
    today, ds, key, spec = RP.ist_date(now), RP.day_start(d), d.isoformat(), SPEC[und]
    first, idx_end, opt_end = ds + RP.OPEN_MIN * 60, ds + (RP.CLOSE_MIN - 1) * 60, ds + (OPT_CLOSE_MIN - 1) * 60
    lists = lists or Lists()
    said = {int(t): (s, int(e or 0)) for t, s, e in conn.execute(
        "SELECT instrument_token, status, to_ts FROM pull_log WHERE day=? ORDER BY id", (key,))}
    errors = offline = streak = lost = 0
    stopped = False

    def ask(inst, end) -> bool:
        """One contract. False = stop asking (Kite cannot be reached, or the market is about to open)."""
        nonlocal errors, offline, streak, stopped
        s, upto = said.get(int(inst["token"]), ("", 0))
        if s == "ok" and upto >= end and not (inst is spot and not _index_whole(_index(conn, spec["token"], d), first, idx_end)):
            return True
        if not allowed(RP.now_ts()):
            stopped = True
            return False
        rows, err = RP.fetch(kite, inst["token"], first, end)
        n = _write(conn, und, inst, rows, first, end)
        bad = bool(err and not rows)
        RP._log(conn, d, inst, first, end, n, "error" if bad else "ok" if n else "empty", err)
        errors += bad
        off = bad and RP._offline(err)
        offline += off
        streak = streak + 1 if off else 0
        return streak < RP.OFFLINE_STREAK

    spot = {"token": spec["token"], "tradingsymbol": f"{und}SPOT", "instrument_type": "SPOT", "strike": 0.0, "expiry": "", "kind": "spot"}
    go = ask(spot, idx_end)
    ix = _index(conn, spec["token"], d)
    n_ix, _, _, lo, hi = ix
    notes: List[str] = []
    todo: List[dict] = [spot]
    expiry = None
    if n_ix:
        rows, expiry, notes = contracts_of(und, d, today, lists)
        near = band(rows, expiry, lo, hi, spec["step"]) if expiry else []
        got = {r["token"] for r in near}
        try:
            held = RP.app_contracts(d, und)
        except Exception as e:
            held = set()
            notes.append(f"the contracts held that day cannot be read ({type(e).__name__})")
        by = {r["tradingsymbol"]: r for r in rows}
        alive = {s[:-len(f"{r['strike']:g}{r['instrument_type']}")] for s, r in by.items()}      # "SENSEX26D17": the expiries that lived on day d
        for sym in sorted(held):
            if sym not in by and alive and not sym.startswith(tuple(alive)):
                continue                                  # a trade never closed in the app, its contract expired before day d: no part of the day
            if sym not in by:
                lost += 1
                notes.append(f"held, but in no contract list: {sym}")
            elif by[sym]["token"] not in got:
                near.append(dict(by[sym], kind="held"))
        todo += near
        for r in near:
            if r["expiry"] < today.isoformat():           # Kite has forgotten it
                if said.get(r["token"], ("",))[0] not in ("ok", "empty"):
                    lost += 1
                    if said.get(r["token"], ("",))[0] != "expired":
                        RP._log(conn, d, r, None, None, 0, "expired", "expired before it was recorded")
            elif go:
                go = ask(r, idx_end if r["expiry"] == key else opt_end)
    else:
        notes.append("no index candles")
    conn.executemany("INSERT OR IGNORE INTO band (day, instrument_token, tradingsymbol, instrument_type, strike, expiry, kind, reason, added_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?)", [(key, r["token"], r["tradingsymbol"], r["instrument_type"], r["strike"], r["expiry"],
                                                     r["kind"], "evening", now) for r in todo])
    conn.commit()
    if n_ix and not _index_whole(ix, first, idx_end):
        notes.append(f"{n_ix} of {RP.EXPECTED_BARS} index minutes")
    thin = _thin(conn, und, d, expiry, lo, hi) if expiry else None
    if thin:
        notes.append(thin)
    return _grade(conn, d, now, todo, notes=notes, errors=errors, lost=lost, n_ix=n_ix, offline=bool(offline), stopped=stopped)


def _thin(conn, und: str, d: date, expiry: str, lo: float, hi: float) -> Optional[str]:
    """The strikes from CHAIN_STEPS under the day's low to as many over its high: 80 % of them need candles on each side."""
    step, ds = SPEC[und]["step"], RP.day_start(d)
    a, b = (math.floor(lo / step) - RP.CHAIN_STEPS) * step, (math.ceil(hi / step) + RP.CHAIN_STEPS) * step
    have = dict(conn.execute("SELECT instrument_type, COUNT(DISTINCT strike) FROM main.backtest_candles_1m WHERE underlying=? AND expiry=? AND ts>=? AND ts<? "
                             "AND strike BETWEEN ? AND ? AND instrument_type IN ('CE','PE') GROUP BY instrument_type", (und, expiry, ds, ds + 86400, a, b)).fetchall())
    want = int((b - a) // step) + 1
    ce, pe = int(have.get("CE") or 0), int(have.get("PE") or 0)
    return None if min(ce, pe) >= RP.CHAIN_MIN_SHARE * want else f"only {ce} calls and {pe} puts of the {want} strikes around the money"


def _grade(conn, d: date, now: int, todo: list, *, notes: list, errors: int, lost: int, n_ix: int, offline: bool, stopped: bool) -> dict:
    ds, key = RP.day_start(d), d.isoformat()
    per = dict(conn.execute("SELECT instrument_token, COUNT(*) FROM main.backtest_candles_1m WHERE ts>=? AND ts<? GROUP BY instrument_token",
                            (ds, ds + 86400)).fetchall())
    whole = not (notes or errors or lost or offline or stopped)
    quality = "clean" if whole else "partial" if per else "lost"
    tries = int(RP.day_status(conn, d).get("attempts") or 0) + (0 if offline or stopped else 1)
    final = now if whole or tries >= TRIES else None
    conn.execute("INSERT OR REPLACE INTO day_status (day, band_n, pulled_n, lost_n, error_n, bars, spot_bars, completeness, quality, last_pull_at, final_at, "
                 "attempts, notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (key, len(todo), sum(1 for r in todo if per.get(r["token"])), lost, errors, sum(per.values()), n_ix, None, quality, now, final, tries,
                  json.dumps(sorted(set(notes)))[:2000] if notes else None))
    conn.commit()
    return dict(RP.day_status(conn, d), offline=offline, stopped=stopped)


# ---------------------------------------------------------------- which days, and the pass
_HAS: Dict[tuple, bool] = {}             # (index, day, the download's size and time) -> the download has the day


def _downloaded(und: str, d: date) -> bool:
    p = RD.main_db_path().parent / "corpus" / f"{und}.db"
    try:
        st = os.stat(p)
    except OSError:
        return False
    k = (und, d, st.st_size, st.st_mtime_ns)
    if k not in _HAS:
        if len(_HAS) > 200:
            _HAS.clear()
        _HAS[k] = corpus_has(und, d)
    return _HAS[k]


def due_days(now: int) -> List[Tuple[str, date]]:
    """What is still to be fetched: today from 15:50, then the missed days (newest first)."""
    from app.recorder import rec_jobs as RJ
    today, today_, back = RP.ist_date(now), [], []
    for und in SPEC:
        conn = RD.connect(path_for(und))
        try:
            for n in range(DAYS_BACK + 1):
                d = today - timedelta(days=n)
                if d < RD.CUTOVER or not RJ.is_trading_day(d) or (n == 0 and RP.mod_of(now) < FROM_MIN):
                    continue
                st = RP.day_status(conn, d)
                if st.get("final_at") or (st.get("last_pull_at") and now - int(st["last_pull_at"]) < RETRY_S):
                    continue
                if n and _downloaded(und, d):
                    continue
                (today_ if n == 0 else back).append((und, d))
        finally:
            conn.close()
    return today_ + sorted(back, key=lambda x: x[1], reverse=True)[:CATCHUP_PER_PASS]


def run(now: Optional[int] = None, *, kite_factory=None) -> dict:
    """One pass on the recorder's worker, after the NIFTY one. The caller has asked rec_jobs.active(). Never raises."""
    from app.recorder import rec_jobs as RJ
    out: dict = {"days": []}
    left: set = set()                         # indexes whose today is not over yet
    try:
        now = RP.now_ts() if now is None else int(now)
        if not allowed(now) or now < RJ.STATE.kite_backoff_until or now - STATE.last_try < RJ.KITE_BACKOFF_S and STATE.last_error:
            return out
        due = due_days(now)
        if not due:
            return out
        STATE.last_try = now
        left = {u for u, d in due if d == RP.ist_date(now)}
        kite = (kite_factory or RP.resolve_kite)()
        if kite is None:
            raise RuntimeError("no Kite session (log in to Zerodha)")
        lists = Lists()
        STATE.last_error = None
        for und, d in due:
            conn = RD.connect(path_for(und))
            try:
                if not RD.get_meta(conn, FROM_KEY):
                    RD.set_meta(conn, FROM_KEY, RP.ist_date(now).isoformat())
                r = pull_day(conn, kite, und, d, now=now, lists=lists)
            finally:
                conn.close()
            out["days"].append((und, d.isoformat(), r["quality"]))
            if d == RP.ist_date(now) and r["final_at"]:
                left.discard(und)
            RJ._audit(f"{SPEC[und]['say']} {d.isoformat()}: {'recorded whole' if r['quality'] == 'clean' else 'not whole yet' if not r['final_at'] else 'recorded in part'}"
                      f", {r['pulled_n']} of {r['band_n']} contracts" + (f" ({'; '.join(json.loads(r['notes']))})" if r.get("notes") else ""))
            if r["offline"]:
                STATE.last_error = "Kite could not be reached"
            if r["offline"] or r["stopped"]:
                break
    except Exception as e:
        STATE.last_error = f"{type(e).__name__}: {e}"[:300]
        RJ._audit(f"Sensex and BankNifty not recorded (next try in {RJ.KITE_BACKOFF_S // 60} min): {STATE.last_error}")
    if left:
        _stay_awake(now)
    return out


def _stay_awake(now: int) -> None:
    """Today is not whole after this pass: keep the Mac awake until the last try is over (once, a longer one for the running one)."""
    from app.recorder import rec_jobs as RJ
    today = RP.ist_date(now)
    if STATE.awake_day == today or RP.mod_of(now) >= AWAKE_RETRY:
        return
    old, RJ.STATE.awake = RJ.STATE.awake, None
    if RJ.ensure_awake(now, AWAKE_RETRY):
        STATE.awake_day = today
        if old is not None and old.poll() is None:
            old.terminate()
    else:
        RJ.STATE.awake = old


def missed_days(conn, und: str, today: date) -> List[dict]:
    """[{"day", "why": partial | lost}]: the days of the last DAYS_BACK this computer owed, did not get whole and tries no more, and
    that are not downloaded either. Not before its first evening."""
    since = RD.get_meta(conn, FROM_KEY)
    if not since:
        return []
    stop = max(str(since), (today - timedelta(days=DAYS_BACK)).isoformat())
    return [{"day": d, "why": q or "partial"} for d, q in conn.execute(
        "SELECT day, quality FROM day_status WHERE day>=? AND final_at IS NOT NULL AND quality<>'clean' ORDER BY day", (stop,)).fetchall()
        if not _downloaded(und, date.fromisoformat(d))]


def watch(now: Optional[int] = None, *, notify=None) -> List[tuple]:
    """After the pass: one Telegram message to the owner for the days that stay incomplete. -> the (index, day) told. The day a login or
    the network is missing is told with the NIFTY one (rec_jobs.watch_missed). Never raises."""
    from app.recorder import rec_jobs as RJ
    told: List[tuple] = []
    try:
        now = RP.now_ts() if now is None else int(now)
        if not allowed(now) or not RJ.active():
            return told
        words = []
        for und, spec in SPEC.items():
            if not path_for(und).is_file():
                continue
            conn = RD.connect(path_for(und))
            try:
                seen = json.loads(RD.get_meta(conn, ALERTED_KEY) or "{}")
                due = [m for m in missed_days(conn, und, RP.ist_date(now))
                       if not (seen.get(m["day"]) or {}).get("sent") and now - int((seen.get(m["day"]) or {}).get("at") or 0) >= RJ.ALERT_RETRY_S]
            finally:
                conn.close()
            if due:
                told += [(und, m["day"]) for m in due]
                words.append(f"{spec['say']}: " + ", ".join(f"{RJ._day_words(m['day'])} ({RJ._WHY_DAY.get(m['why'], RJ._WHY_DAY['partial'])})" for m in due) + ".")
        if told:
            sent = bool((notify or RJ._tell_owner)("MARKET DATA NOT RECORDED", "\n".join(words + [
                "The app has stopped trying. A Sphinx or Beacon backtest reads " + ("this day" if len({d for _, d in told}) == 1 else "these days")
                + " only after a download: Backtest, Backfill."])))
            for und in {u for u, _ in told}:
                conn = RD.connect(path_for(und))
                try:
                    keep = (RP.ist_date(now) - timedelta(days=2 * DAYS_BACK)).isoformat()
                    seen = {k: v for k, v in json.loads(RD.get_meta(conn, ALERTED_KEY) or "{}").items() if k >= keep}
                    seen.update({d: {"at": now, "sent": sent} for u, d in told if u == und})
                    RD.set_meta(conn, ALERTED_KEY, json.dumps(seen, sort_keys=True))
                finally:
                    conn.close()
            RJ._audit(f"Sensex or BankNifty days not whole, told on Telegram ({'sent' if sent else 'no chat took it'}): {', '.join(' '.join(x) for x in told)}")
    except Exception as e:
        RJ._audit(f"Sensex and BankNifty missed-day check failed: {e!r}")
    return told


def status() -> dict:
    """For the recorder card: {"SENSEX": {"say", "day", "quality", "at", "open", "missed"}, ...} and why the last try failed. Reads only."""
    out: dict = {"why": None, "files": {}}
    if STATE.last_error:
        from app.recorder import rec_jobs as RJ
        out["why"] = RJ.why_not(STATE.last_error)
    from app.backtest.util import day_source as DS
    for und, spec in SPEC.items():
        r, p, miss = None, path_for(und), []
        if p.is_file():
            try:
                c = DS.open_ro(p)
                try:
                    r = c.execute("SELECT day, quality, last_pull_at, final_at FROM day_status ORDER BY day DESC LIMIT 1").fetchone()
                    miss = missed_days(c, und, RP.ist_date(RP.now_ts()))
                finally:
                    c.close()
            except Exception:
                r = None
        out["files"][und] = {"say": spec["say"], "day": r and r[0], "quality": r and r[1], "at": r and r[2], "open": bool(r and not r[3]),
                             "missed": miss}
    return out
''',
    'backend/app/recorder/test_rec_index.py': r'''# backend/app/recorder/test_rec_index.py — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) TC-REC-0240…0252, 0255…0258
#
# The Sensex and BankNifty candles of the day, kept every trading evening (rec_index.py). A throw-away HOME, a fake Kite,
# made-up contract lists; no network, no login, no broker. The clock is the test's own.
#
#   cd backend && PYTHONPATH=$PWD python3 app/recorder/test_rec_index.py
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

HOME = tempfile.mkdtemp(prefix="rec_index_")
os.environ["HOME"] = os.environ["USERPROFILE"] = HOME
for _v in ("SCALP_APP_HOME", "SCALP_RECORDER", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)

import pandas as pd                                                      # noqa: E402

import app.backtest.backfill.kite_backfill as KB                         # noqa: E402
from app.recorder import rec_db as RD                                    # noqa: E402
from app.recorder import rec_index as RX                                 # noqa: E402
from app.recorder import rec_jobs as RJ                                  # noqa: E402
from app.recorder import rec_pull as RP                                  # noqa: E402

KB.THROTTLE_S = KB.BACKOFF_BASE_S = 0.0
IST = timezone(timedelta(hours=5, minutes=30))
OK, FAILS = [0], []
assert str(RD.app_home()).startswith(HOME)


def check(tc, name, ok, note=""):
    if ok:
        OK[0] += 1
    else:
        FAILS.append(tc)
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  [{str(note)[:700]}]" if not ok else ""))


def ts(d, hh, mm):
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST).timestamp())


MON, TUE, WED, THU = date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16), date(2026, 12, 17)
SX_EXP, SX_NEXT, BN_EXP, BN_NEXT = "2026-12-17", "2026-12-24", "2026-12-29", "2027-01-25"
LEVEL = {265: 80000.0, 260105: 52000.0}
CON = {}
for name, exch, mid, exps in (("SENSEX", "BFO", 80000, (SX_EXP, SX_NEXT)), ("BANKNIFTY", "NFO", 52000, (BN_EXP, BN_NEXT))):
    for e in exps:
        for k in range(mid - 3000, mid + 3001, 100):
            for typ in ("CE", "PE"):
                t = 1000 + len(CON)
                CON[t] = {"instrument_token": t, "tradingsymbol": f"{name}{e[2:].replace('-', '')}{k}{typ}", "name": name, "expiry": e, "strike": float(k),
                          "instrument_type": typ, "segment": f"{exch}-OPT", "exchange": exch, "lot_size": 20}
JUNK = [dict(next(iter(CON.values())), instrument_token=9, name="SENSEX50", tradingsymbol="SENSEX5026DEC25000CE"),
        dict(next(iter(CON.values())), instrument_token=8, instrument_type="FUT", tradingsymbol="SENSEX26DECFUT")]


class Kite:
    def __init__(self):
        self.calls, self.fail, self.down, self.tick, self.short = [], set(), None, 0, set()

    def historical_data(self, instrument_token, from_date, to_date, interval, oi=False):
        t = int(instrument_token)
        self.calls.append((t, from_date[:16], to_date[:16], interval, oi))
        NOW[0] += self.tick
        if self.down:
            raise self.down
        if t in self.fail:
            raise RuntimeError("Kite says no")
        lo, hi = (int(datetime.fromisoformat(x).replace(tzinfo=IST).timestamp()) for x in (from_date, to_date))
        out = []
        for i, x in enumerate(range(lo - lo % 60, hi + 1, 60)):
            if t in self.short and i > 200:
                break
            p = LEVEL.get(t, 100.0) + (i % 40) * (5.0 if t in LEVEL else 0.05)
            out.append({"date": datetime.fromtimestamp(x, IST), "open": p, "high": p + 1, "low": p - 1, "close": p, "volume": 0 if t in LEVEL else 20, "oi": 0 if t in LEVEL else 1000 + i})
        return out


NOW, SAID, KITE = [0], [], [Kite()]
RP.now_ts = lambda: NOW[0]
RJ._audit = lambda m: SAID.append(m)
RJ.is_trading_day = lambda d: d.weekday() < 5
RJ.is_admin = lambda: True
HELD = {}
RP.app_contracts = lambda d, name="NIFTY": set(HELD.get((d, name), ()))
LIST = [None]


def lists(day=None, rows=None):
    """The list the app has now, and the ones it kept, as the real files."""
    import app.fetcher.zerodha_instruments as ZI
    ZI.load_instruments_df = lambda *a, **k: pd.DataFrame([dict(r, expiry=date.fromisoformat(r["expiry"])) for r in [*CON.values(), *JUNK] if r["expiry"] >= RP.ist_date(NOW[0]).isoformat()])


lists()


def keep_list(d):
    RP._snapshot_dir().mkdir(parents=True, exist_ok=True)
    for exch in ("NFO", "BFO"):
        pd.DataFrame([r for r in [*CON.values(), *JUNK] if r["exchange"] == exch and r["expiry"] >= d.isoformat()]).to_csv(RP._snapshot_dir() / f"{exch}_{d.isoformat()}.csv", index=False)


def reset(d=None, hh=0, mm=0):
    shutil.rmtree(RD.app_home() / "backtest", ignore_errors=True)
    shutil.rmtree(RP._snapshot_dir(), ignore_errors=True)
    RD._SCHEMA_DONE.clear(), RX._HAS.clear(), SAID.clear(), HELD.clear()
    RX.STATE.last_error, RX.STATE.last_try, RJ.STATE.kite_backoff_until = None, 0, 0
    KITE[0] = Kite()
    if d:
        NOW[0] = ts(d, hh, mm)


def go(d, hh, mm, only_today=True):
    """One pass at that time. only_today: the days before are not looked at."""
    NOW[0] = ts(d, hh, mm)
    back, RX.DAYS_BACK = RX.DAYS_BACK, 0 if only_today else RX.DAYS_BACK
    try:
        return RX.run(NOW[0], kite_factory=lambda: KITE[0])["days"]
    finally:
        RX.DAYS_BACK = back


def rows(und, sql, *a):
    c = sqlite3.connect(RX.path_for(und))
    try:
        return c.execute(sql, a).fetchall()
    finally:
        c.close()


def status(und, d):
    c = RD.connect(RX.path_for(und))
    try:
        return RP.day_status(c, d)
    finally:
        c.close()


print("── the evening ──")
reset()
HELD[(WED, "SENSEX")] = {f"SENSEX26122483000PE", f"SENSEX26121780000CE"}
early = [go(WED, *t) for t in ((8, 55), (9, 20), (12, 0), (15, 40), (15, 49))]
no_calls = len(KITE[0].calls)
done = go(WED, 15, 50)
K = {und: rows(und, "SELECT DISTINCT expiry, strike, instrument_type, tradingsymbol FROM backtest_candles_1m WHERE instrument_type<>'SPOT'") for und in RX.SPEC}
sx = sorted({k for e, k, _, _ in K["SENSEX"] if e == SX_EXP})
check("TC-REC-0240", "Kite is asked from 15:50 on, not once between 08:55 and 15:50 of a trading day; then both indexes are recorded whole",
      early == [[]] * 5 and no_calls == 0 and done == [("SENSEX", "2026-12-16", "clean"), ("BANKNIFTY", "2026-12-16", "clean")], (early, no_calls, done, status("SENSEX", WED)))
check("TC-REC-0241", "the nearest Sensex week and BankNifty month, calls and puts, from 16 strikes under the day's low to 16 over its high, and a contract a strategy held outside of that; no SENSEX50, no future",
      sx[0] == 79900 - 1600 and sx[-1] == 80200 + 1600 + 0 and len(sx) == (sx[-1] - sx[0]) / 100 + 1 and {(e, k) for e, k, _, _ in K["SENSEX"] if e != SX_EXP} == {(SX_NEXT, 83000.0)}
      and {e for e, *_ in K["BANKNIFTY"]} == {BN_EXP} and all(n == 2 * len(sx) for n in [sum(e == SX_EXP for e, *_ in K["SENSEX"])]) and not [s for *_, s in K["SENSEX"] if "SENSEX50" in s], (sx[0], sx[-1], len(sx)))
t0 = ts(WED, 9, 15)
opt = rows("SENSEX", "SELECT MIN(ts), MAX(ts), COUNT(*), MIN(oi) FROM backtest_candles_1m WHERE tradingsymbol='SENSEX26121780000CE'")[0]
spot = rows("BANKNIFTY", "SELECT MIN(ts), MAX(ts), COUNT(*), MIN(tradingsymbol), MIN(instrument_token) FROM backtest_candles_1m WHERE instrument_type='SPOT'")[0]
check("TC-REC-0242", "the index from 09:15 to 15:29 and the options to 15:44, minute by minute with open interest, in files of their own beside the NIFTY one; the downloads are not written",
      opt == (t0, ts(WED, 15, 44), 390, 1000) and spot == (t0, ts(WED, 15, 29), 375, "BANKNIFTYSPOT", 260105) and RX.path_for("SENSEX") == RD.db_path().with_name("SENSEX.db")
      and not (RD.main_db_path().parent / "corpus").exists() and not RD.db_path().exists() and all(c[3] == "minute" and c[4] is True for c in KITE[0].calls), (opt, spot))
n = len(KITE[0].calls)
again = go(WED, 16, 30)
check("TC-REC-0243", "a day that is whole is not asked for again", again == [] and len(KITE[0].calls) == n and len({c[0] for c in KITE[0].calls}) == n, (again, n))

print("── when something fails ──")
reset()
bad = next(t for t, r in CON.items() if r["tradingsymbol"] == "SENSEX26121780100PE")
KITE[0].fail = {bad}
one = go(WED, 15, 50)
n = len(KITE[0].calls)
soon = go(WED, 16, 5)
KITE[0].fail = set()
KITE[0].calls.clear()
two = go(WED, 16, 10)
check("TC-REC-0244", "one contract that failed keeps the day open; twenty minutes later only that one is asked for, and the day is whole",
      one[0] == ("SENSEX", "2026-12-16", "partial") and one[1][2] == "clean" and soon == [] and two == [("SENSEX", "2026-12-16", "clean")] and [c[0] for c in KITE[0].calls] == [bad], (one, soon, two, len(KITE[0].calls)))
reset()
KITE[0].fail = {bad}
tries = [go(WED, 16 + i // 2, 30 * (i % 2)) for i in range(7)]
st = status("SENSEX", WED)
check("TC-REC-0245", "after five tries the day stays as it is, marked as recorded in part, and is not asked for any more",
      [bool(x) for x in tries] == [True] * 5 + [False] * 2 and st["quality"] == "partial" and st["attempts"] == 5 and st["final_at"] and not RX.day_ready("SENSEX", WED) and RX.day_ready("BANKNIFTY", WED), (tries, st))
reset()
KITE[0].down = ConnectionError("no route")
off = go(WED, 15, 50)
n = len(KITE[0].calls)
soon = go(WED, 15, 55)
st = status("SENSEX", WED)
KITE[0].down = None
on = go(WED, 16, 11)
NOW[0] = ts(WED, 16, 11)
check("TC-REC-0246", "no internet: the pull stops at once, uses up no try, waits, and the day is whole later the same evening",
      off == [("SENSEX", "2026-12-16", "lost")] and n <= 4 and soon == [] and st["attempts"] == 0 and not st["final_at"] and [x[2] for x in on] == ["clean", "clean"] and RX.STATE.last_error is None, (off, n, soon, st, on))
reset()
r = RX.run(ts(WED, 15, 50), kite_factory=lambda: None)
NOW[0] = ts(WED, 15, 50)
said = [x for x in SAID if "not recorded" in x]
w1 = RX.status()["why"]
reset()
KITE[0].short = {265}
sh = go(WED, 15, 50)
KITE[0].short = set()
sh2 = go(WED, 16, 20)
check("TC-REC-0247", "no Zerodha login is said and nothing raises; an index that stops at 12:36 is no whole day and is asked for again",
      r["days"] == [] and len(said) == 1 and w1 == "login" and sh[0][2] == "partial" and sh2[0] == ("SENSEX", "2026-12-16", "clean"), (r, said, w1, sh, sh2))

print("── missed days ──")
reset()
keep_list(MON)
c = go(WED, 7, 0, only_today=False)
check("TC-REC-0248", "days the app was closed are fetched the next morning before 08:55 while their contracts live, newest first and three a pass; the list of contracts kept that week shows that none had expired",
      c == [("SENSEX", "2026-12-15", "clean"), ("BANKNIFTY", "2026-12-15", "clean"), ("SENSEX", "2026-12-14", "clean")], c)
reset()
keep_list(MON)
gone = go(date(2026, 12, 19), 10, 0, only_today=False) + go(date(2026, 12, 19), 10, 5, only_today=False)     # a Saturday: the week of the 17th has left Kite
got = status("SENSEX", THU)
bn = status("BANKNIFTY", THU)
idx = rows("SENSEX", "SELECT COUNT(*) FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts>=? AND ts<?", ts(THU, 0, 0), ts(THU, 23, 59))[0][0]
nxt = rows("SENSEX", "SELECT COUNT(*) FROM backtest_candles_1m WHERE expiry=? AND ts>=? AND ts<?", SX_NEXT, ts(THU, 0, 0), ts(THU, 23, 59))[0][0]
RP._snapshot_dir().joinpath("BFO_2026-12-14.csv").unlink()
conn = RD.connect(RX.path_for("SENSEX"))
nolist = RX.pull_day(conn, KITE[0], "SENSEX", WED, now=NOW[0])
conn.close()
check("TC-REC-0249", "a week that has expired cannot be fetched any more: the day is never marked whole, next week's contracts are not taken for it, its index is kept; without a kept list the day is not trusted either",
      got["quality"] == "partial" and got["lost_n"] > 60 and idx == 375 and nxt == 0 and bn["quality"] == "clean" and nolist["quality"] == "partial" and "no contract list of that day was kept" in nolist["notes"], (gone, got, idx, nxt, bn["quality"], nolist))
reset()
keep_list(MON)
KITE[0].tick = 60                                                    # every question takes a minute
late = go(WED, 8, 40, only_today=False)
check("TC-REC-0250", "a pull still running at 08:55 stops there and the day stays open, without using up a try",
      late == [("SENSEX", "2026-12-15", "partial")] and len(KITE[0].calls) == 15 and status("SENSEX", TUE)["attempts"] == 0 and not status("SENSEX", TUE)["final_at"], (late, len(KITE[0].calls)))

print("── who asks, and who reads ──")
reset(WED, 15, 50)
from app.backtest.util import compact_store as CS                        # noqa: E402
(RD.main_db_path().parent / "corpus").mkdir(parents=True)
w = sqlite3.connect(RD.main_db_path().parent / "corpus" / "SENSEX.db")
CS.create_compact(w)
R_ = [(1, ts(TUE, 9, 15) + 60 * i, "SENSEX", "SENSEXSPOT", "SPOT", 0.0, "", 1.0, 1.0, 1.0, 1.0, 0, 0) for i in range(375)]
R_ += [(9_000_000_100 + 2 * k + s, ts(TUE, 9, 15), "SENSEX", f"X{k}{s}", ("CE", "PE")[s], float(k), SX_EXP, 1.0, 1.0, 1.0, 1.0, 5, 5) for k in range(20) for s in (0, 1)]
RD.write_candles(w, R_)
w.commit(), w.close()
keep_list(MON)
NOW[0] = ts(WED, 7, 0)
due = RX.due_days(NOW[0])
ready = (RX.day_ready("SENSEX", TUE), RX.day_ready("SENSEX", "2026-12-14"), RX.day_ready("BANKNIFTY", TUE), RX.day_ready("NIFTY", TUE))
calls = []
real, RX.run = RX.run, lambda: calls.append(1)
rp, wm, RJ.run_pass, RJ.watch_missed = RJ.run_pass, RJ.watch_missed, lambda: calls.append("nifty"), lambda: None
RJ._driver_pass()
spawned, sp = [], RJ._spawn
RJ._spawn = lambda f, *a, **k: spawned.append(f)
os.environ["SCALP_SUPERVISED"] = "systemd"
RJ.recorder_driver_job()
os.environ.pop("SCALP_SUPERVISED")
RJ.recorder_driver_job()
RJ._spawn, RX.run, RJ.run_pass, RJ.watch_missed = sp, real, rp, wm
check("TC-REC-0251", "a missed day the download has is not fetched again and counts as ready to read; the pull runs after the NIFTY one on the same worker, and never on a server",
      ("SENSEX", TUE) not in due and ("BANKNIFTY", TUE) in due and ready == (True, False, False, False) and calls == ["nifty", 1] and spawned == [RJ._driver_pass], (due, ready, calls, spawned))
go(WED, 15, 50)
s = RX.status()
check("TC-REC-0252", "the recorder card gets the last day of both, whether it is whole, and when it was stored",
      s["why"] is None and s["files"]["BANKNIFTY"] == {"say": "BankNifty", "day": "2026-12-16", "quality": "clean", "at": ts(WED, 15, 50), "open": False, "missed": []}, s)

print("── what stays incomplete ──")
reset()
HELD[(TUE, "SENSEX")] = HELD[(WED, "SENSEX")] = {"SENSEX26121081000CE"}      # bought in the week before, never closed in the app
old = [go(d, 15, 50) for d in (TUE, WED)]
HELD[(THU, "SENSEX")] = {"SENSEX26121799900CE"}
odd = go(THU, 15, 50)
check("TC-REC-0255", "an open trade in a contract that expired before the day is no part of the day: the day is whole; a held contract of a week that lives and is in no list keeps it open",
      [x[0][2] for x in old] == ["clean", "clean"] and RX.day_ready("SENSEX", WED) and odd[0][2] == "partial" and "SENSEX26121799900CE" in status("SENSEX", THU)["notes"], (old, odd, status("SENSEX", WED)))

reset()
KITE[0].fail = {bad}
MSG, CHAT = [], [False]


def tell(title, text):
    MSG.append((title, text))
    return CHAT[0]


w0 = []
for i in range(5):
    w0.append((go(WED, 16 + i // 2, 30 * (i % 2)), RX.watch(NOW[0], notify=tell) if i < 4 else None)[1])
w1 = RX.watch(ts(WED, 18, 0), notify=tell)
CHAT[0] = True
w2, w3 = RX.watch(ts(WED, 18, 30), notify=tell), RX.watch(ts(WED, 19, 0), notify=tell)
w4 = RX.watch(ts(WED, 21, 0), notify=tell)
NOW[0] = ts(THU, 15, 55)
KITE[0].fail = set()
go(THU, 15, 55)
s = RX.status()["files"]
wd = RX.watch(ts(THU, 12, 0), notify=tell)
(RD.main_db_path().parent / "corpus").mkdir(parents=True, exist_ok=True)
w = sqlite3.connect(RD.main_db_path().parent / "corpus" / "SENSEX.db")
CS.create_compact(w)
RD.write_candles(w, [(*r[:1], r[1] + 86400, *r[2:]) for r in R_])
w.commit(), w.close()
s2 = RX.status()["files"]["SENSEX"]
check("TC-REC-0256", "a day given up as incomplete is told to the owner on Telegram once (again after an hour when no chat took it) and stays on the card after the next evening, until it is downloaded",
      w0 == [[], [], [], [], None] and w1 == w3 == [("SENSEX", "2026-12-16")] and w2 == w4 == wd == [] and len(MSG) == 2 and MSG[0] == ("MARKET DATA NOT RECORDED",
      "Sensex: Wed 16 Dec (recorded only in part).\nThe app has stopped trying. A Sphinx or Beacon backtest reads this day only after a download: Backtest, Backfill.")
      and s["SENSEX"]["day"] == "2026-12-17" and s["SENSEX"]["quality"] == "clean" and s["SENSEX"]["missed"] == [{"day": "2026-12-16", "why": "partial"}] and s["BANKNIFTY"]["missed"] == [] and s2["missed"] == [],
      (w0, w1, w2, w3, w4, MSG, s, s2["missed"]))
reset()
keep_list(MON)
sat = date(2026, 12, 19)
for i in range(12):
    go(sat, 10 + i // 2, 30 * (i % 2), only_today=False)
n = rows("SENSEX", "SELECT COUNT(*) FROM day_status WHERE final_at IS NOT NULL AND quality<>'clean'")[0][0]
MSG.clear()
first = (RX.watch(ts(sat, 17, 0), notify=tell), RX.status()["files"]["SENSEX"]["missed"])
check("TC-REC-0257", "days before the first evening of this computer are fetched when Kite still has them, and nothing is said about those it has not", n > 0 and first == ([], []) and MSG == [], (n, first))


class Proc:
    ended = False

    def poll(self):
        return None

    def terminate(self):
        self.ended = True


reset()
RX.STATE.awake_day = None
until, ea, first_one = [], RJ.ensure_awake, Proc()
RJ.STATE.awake, RJ.ensure_awake = first_one, lambda now, m: until.append(m) or True
go(WED, 15, 50)
whole = list(until)
reset()
KITE[0].fail = {bad}
go(WED, 15, 50), go(WED, 16, 10)
RJ.ensure_awake, RJ.STATE.awake = ea, None
check("TC-REC-0258", "while today is not whole the Mac is kept awake for all five tries (until 17:25), asked for once; not when the first try was enough",
      whole == [] and until == [17 * 60 + 25] and first_one.ended and RX.AWAKE_RETRY > RX.FROM_MIN + (RX.TRIES - 1) * RX.RETRY_S // 60, (whole, until, first_one.ended))

shutil.rmtree(HOME, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
''',
    'frontend/scripts/test_data_notes.mjs': r'''// frontend/scripts/test_data_notes.mjs — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) TC-SPH-0439, TC-SPH-0440
//   node frontend/scripts/test_data_notes.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src", "pages");
const read = (p) => readFileSync(join(SRC, p), "utf8");
let pass = 0, fail = 0;
const check = (id, what, ok, note = "") => { ok ? pass++ : fail++; console.log(`  ${ok ? "PASS" : "FAIL"}  ${id} ${what}${ok ? "" : `  [${note}]`}`); };
const V = await import(`data:text/javascript,${encodeURIComponent(read("backtest/notesText.js"))}`);

const A = 'BankNifty candles are missing for 28 and 29 Dec 2026. The range break was judged on two indexes, so these days can differ.';
const B = "Sphinx asked for a trade on the evening of 29 Dec 2026. It is left out: the session it would be sold in is not stored.";
const page = read("Backtest.jsx");
const esc = new Function(`${page.match(/function csvEscape[\s\S]*?\n}/)[0]}; return csvEscape;`)();
const buildCsv = new Function("csvEscape", "notesCsv", "fmtTs", "netOf", "fibPointsByYear", "fibPointsByRule", `${page.match(/function buildCsv[\s\S]*?\n}\n/)[0]}; return buildCsv;`)(esc, V.notesCsv, String, (t) => t.net_pnl, () => [], () => []);
const sum = { total_trades: 0, wins: 0, losses: 0 };
const csv = buildCsv([], sum, null, "SNX_V1", { lots: 10 }, { data_notes: [A, B], sessions: 2 }).split("\n");
const at = csv.indexOf("DATA NOTES");
check("TC-SPH-0439", "the CSV names the days without candles under DATA NOTES, a sentence a line, before the settings; a run over whole days has no such part",
  at > csv.indexOf("SUMMARY") && at < csv.indexOf("CONFIG") && csv[at + 1] === `"${A}"` && csv[at + 2] === B && csv[at + 3] === ""
  && csv.filter((x) => x.includes("28 and 29 Dec")).length === 1 && !buildCsv([], sum, null, "SNX_V1", { lots: 10 }, { sessions: 2 }).includes("DATA NOTES"), csv.slice(at, at + 4).join(" / "));
check("TC-SPH-0440", "the result shows the sentences also when there was not one trade; a missing day is a warning, a left-out evening trade only a remark",
  V.notesTitle([A, B]) === "Some market data is missing." && V.notesTitle([B]) === "Good to know." && V.notesOf(null).length === 0 && V.notesOf({ data_notes: "x" }).length === 0
  && ["SphinxBacktest", "BeaconBacktest"].every((f) => read(`backtest/${f}.jsx`).includes("if (!legs.length) return <DataNotes diag={diag} />;"))
  && ["SphinxLegs", "BeaconLegs"].every((c) => page.includes(`<${c} trades={trades} Card={Card} diag={runDiagOf(s)} />`)));
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
''',
    'frontend/src/pages/backtest/DataNotes.jsx': r'''// frontend/src/pages/backtest/DataNotes.jsx — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410)
// The days without candles, named above the result of a Sphinx or Beacon backtest. Words: notesText.js.
import React from "react";
import { spacing } from "../../tokens";
import { Notice } from "../../components/kit/ui";
import { notesOf, notesTitle } from "./notesText";

export function DataNotes({ diag }) {
  const notes = notesOf(diag), title = notesTitle(notes);
  if (!notes.length) return null;
  return <Notice data-run-notes tone={title === "Good to know." ? "info" : "warn"} title={title} style={{ marginBottom: spacing.lg }}
    text={notes.map((x) => <span key={x} style={{ display: "block", marginTop: spacing.xs }}>{x}</span>)} />;
}
''',
    'frontend/src/pages/backtest/notesText.js': r'''// frontend/src/pages/backtest/notesText.js — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410)
// What a run says about candles that are not stored: the sentences come from the runner (diag "data_notes"). No JSX and
// no imports, so node can test it (frontend/scripts/test_data_notes.mjs).
export const notesOf = (diag) => (Array.isArray(diag?.data_notes) ? diag.data_notes.filter((x) => typeof x === "string" && x) : []);

// The lines of the CSV, before its settings and trades; none for a run over whole days.
export const notesCsv = (diag, esc) => {
  const notes = notesOf(diag);
  return notes.length ? ["DATA NOTES", ...notes.map(esc), ""] : [];
};

export const notesTitle = (notes) => (notes.some((x) => / missing /.test(x)) ? "Some market data is missing." : "Good to know.");
''',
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
    _on = [os.path.relpath(p, repo) for rel in EDITS for p in copies(rel) if os.path.exists(p) and FENCE in rd(p) and not applied(rd(p), rel)]
    if _on: die("a later change stands on this one in " + ", ".join(_on) + ": roll that one back first (nothing was changed)")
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
print(f"ok {FENCE} applied: Sensex and BankNifty are recorded every trading evening, and a backtest names the days without candles. Commit the changed files and this script.")
