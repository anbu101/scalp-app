#!/usr/bin/env python3
# apply_replay_index.py — fence REPLAY_OWN_INDEX_20261228 (TD-398; DEF-379)
# 28 Dec 2026: Trade Replay for Beacon (BB_V3, BankNifty) and Sphinx (SNX_V1, Sensex). Both opened an empty chart for every trade after the last
# Dhan download, because their charts read only that download. What Kite gives for the two indices and their options now goes into files of
# their own, ~/.scalp-app/backtest/replay/<INDEX>.db, which only the replay of Paper and Live trades and the chart without a trade read. The
# downloads, NIFTY's recorder, the backtests, the replay of a stored backtest and the engines are untouched. After the close (15:52, 16:52) the
# candles of the last seven days' trades are kept, because Kite forgets an option when it expires. Each trade opens alone (all their rows carry
# one group name). The live chart draws its own index's price, and the line above it names that index.
# Display only: no engine, no order, no backtest reads this. Parent: LIVE_CHART_FIX_20261228. New suite: test_replay_own_index.py.
# Run: python3 apply_replay_index.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'REPLAY_OWN_INDEX_20261228'
PARENTS = {'backend/app/backtest/replay/live_replay.py': 'LIVE_CHART_FIX_20261228', 'backend/app/utils/test_snx_places.py': 'LIVE_CHART_FIX_20261228', 'frontend/scripts/test_ui_check.mjs': 'UI_CHECK2_20261228'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_replay_index.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/backtest/replay", "backend/app/utils/test_snx_places.py", "backend/app/recorder", "frontend/scripts/test_ui_check.mjs"]
EDITS = {
    'backend/app/api_server.py': [
        ('            write_audit_log(f"[SYSTEM] data recorder NOT scheduled: {_rec_job_err!r}")\n        # ── BROKER_RECON_20261029 ── broker vs app positions every 45 s (alert-only,\n',
         '            write_audit_log(f"[SYSTEM] data recorder NOT scheduled: {_rec_job_err!r}")\n        # ── REPLAY_OWN_INDEX_20261228 ── the candles of Beacon\'s and Sphinx\'s trades, for their replay, before the contracts\n        # expire (Kite forgets them then). Charts only; asks Kite for nothing when there is no such trade.\n        try:\n            from app.backtest.replay.live_replay import keep_job\n            scheduler.add_job(\n                keep_job, trigger="cron", day_of_week="mon-fri", hour="15-16", minute=52, id="replay_keep_candles",\n                replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=3600, timezone="Asia/Kolkata")\n        except Exception as _keep_job_err:\n            write_audit_log(f"[SYSTEM] replay candles NOT scheduled: {_keep_job_err!r}")\n        # ── BROKER_RECON_20261029 ── broker vs app positions every 45 s (alert-only,\n'),
    ],
    'backend/app/backtest/replay/live_replay.py': [
        ('SPOT_FALLBACK_SYMBOL = "NIFTYSPOT"\n\n',
         'SPOT_FALLBACK_SYMBOL = "NIFTYSPOT"\n# ── REPLAY_OWN_INDEX_20261228 ── (DEF-379) Beacon trades BankNifty and Sphinx Sensex. Their candles came from the Dhan downloads alone,\n# which nobody makes every day, so every newer trade opened an empty chart. What Kite gives for them goes into backtest/replay/<INDEX>.db.\n# Only this file reads those: the engines and the backtests count the days of corpus/<INDEX>.db, so nothing is ever added there.\nOWN_INDEX = {"BANKNIFTY": (260105, "BANKNIFTYSPOT"), "SENSEX": (265, "SENSEXSPOT")}      # index -> Kite\'s token, its name in the downloads\nOWN_BACK_DAYS = 7               # calendar days of the index before the trade (nothing of theirs is drawn that needs a longer run-up)\nKEEP_DAYS = 7                   # keep_job: trades that ended this many days ago or later\n\n'),
        ('                df = df[df["segment"].astype(str).str.startswith("NFO")]\n',
         '                seg = df["segment"].astype(str)\n                df = df[seg.str.startswith("NFO") | (seg.str.startswith("BFO") & (df["name"] == "SENSEX"))]   # ── REPLAY_OWN_INDEX_20261228 ── Sphinx\'s\n'),
        ('def _ro(path: str, underlying: str = "NIFTY"):\n',
         'def _ro(path: str, underlying: str = "NIFTY", own: Optional[str] = None):\n'),
        ('        return open_union_ro(path, underlying)\n',
         '        return open_union_ro(path, underlying, own)\n'),
        ('    if me["group_id"]:\n',
         '    if _own_index(sid):   # ── REPLAY_OWN_INDEX_20261228 ── one option a trade; every row of theirs carries the same group ("BB3", "SNX")\n        cand = [hit]\n    elif me["group_id"]:\n'),
        ('def ensure_candles(legs: List[dict], underlying: str, *, prev_sessions: int = 0) -> List[str]:\n',
         'def ensure_candles(legs: List[dict], underlying: str, *, prev_sessions: int = 0, main: Optional[str] = None) -> List[str]:\n'),
        ('            _fill(legs, underlying, notes, prev_sessions)\n',
         '            _fill(legs, underlying, notes, prev_sessions, main)\n'),
        ('def _fill(legs, underlying, notes, prev_sessions):\n    if (underlying or "").upper() == "SENSEX":   # ── SNX_V1_20261228 ── it has its own download; the recorder is NIFTY\'s\n        notes.append("the chart shows what the Sensex download holds (Backtest, Backfill); days after it are not drawn")\n',
         'def _older_fills(c, sym: str, lo: int, hi: int) -> None:\n    """── REPLAY_OWN_INDEX_20261228 ── Until v12.0.134 a BankNifty contract\'s minutes went into NIFTY\'s recorder, where no chart looked for\n    them. Kite forgets a contract when it expires, so they are taken over from there."""\n    from app.recorder.rec_db import COLS, db_path_for, write_candles\n    p = db_path_for(RC.runs_db_path())\n    if not p.exists():\n'),
        ('    path = RC.runs_db_path()\n',
         '    o = _ro(str(p), "")\n    try:\n        rows = o.execute(f"SELECT {COLS} FROM backtest_candles_1m WHERE tradingsymbol=? AND ts>=? AND ts<?", (sym, lo, hi)).fetchall()\n    finally:\n        o.close()\n    if rows:\n        write_candles(c, rows, "ignore")\n        c.commit()\n\n\ndef _fill(legs, underlying, notes, prev_sessions, main=None):\n    path = main or RC.runs_db_path()\n'),
        ('    c = open_fill(path)\n',
         '    und = (underlying or "NIFTY").upper()\n    own = own_file(und)   # ── REPLAY_OWN_INDEX_20261228 ──\n    c = open_fill(path, own)\n    by_sym: Dict[str, List[dict]] = {}                       # ── REPLAY_OWN_INDEX_20261228 ── contract -> its trades: one contract can be traded on several days\n    for t in legs:\n        if not t.get("ghost"):                               # ── TRADE_REPLAY_WATCH_20261021 ── spot-only fill\n            by_sym.setdefault(t["tradingsymbol"], []).append(t)\n    gone = lambda sym, dd: (f"{sym}: no candles for {\', \'.join(d.isoformat() for d in dd[:3])}{\'…\' if len(dd) > 3 else \'\'}. Kite has none of an "   # noqa: E731\n                            f"option that has expired; a Backfill of {und} that reaches the day brings them")\n'),
        ('        und = (underlying or "NIFTY").upper()\n        if und == "NIFTY":\n',
         '        if und == "NIFTY" or own:\n            ktok, ksym = OWN_INDEX.get(und, (SPOT_KITE_TOKEN, SPOT_FALLBACK_SYMBOL))\n'),
        ('                           "WHERE underlying=\'NIFTY\' AND instrument_type=\'SPOT\' LIMIT 1").fetchone()\n            ident = (int(sp[0]), "NIFTY", sp[1], "SPOT", 0.0, "") if sp else \\\n                (SPOT_KITE_TOKEN, "NIFTY", SPOT_FALLBACK_SYMBOL, "SPOT", 0.0, "")\n            sdays = _sessions(d0 - timedelta(days=WARM_CAL_DAYS + 3 * max(0, prev_sessions)), d1)\n',
         '                           "WHERE underlying=? AND instrument_type=\'SPOT\' LIMIT 1", (und,)).fetchone()\n            ident = (int(sp[0]) if sp else ktok, und, sp[1] if sp else ksym, "SPOT", 0.0, "")\n            sdays = _sessions(d0 - timedelta(days=OWN_BACK_DAYS if own else WARM_CAL_DAYS + 3 * max(0, prev_sessions)), d1)\n'),
        ('            st = _day_stats(c, "underlying=\'NIFTY\' AND expiry=\'\' AND instrument_type=\'SPOT\'", (), lo, hi)\n            need = _needed(st, sdays, "SPOT:NIFTY", today)\n',
         '            st = _day_stats(c, "underlying=? AND expiry=\'\' AND instrument_type=\'SPOT\'", (und,), lo, hi)\n            need = _needed(st, sdays, f"SPOT:{und}", today)\n'),
        ('                jobs.append((ident, SPOT_KITE_TOKEN, need, "NIFTY spot"))\n',
         '                jobs.append((ident, ktok, need, f"{und} spot"))\n'),
        ('        seen = set()\n        for t in legs:\n            if t.get("ghost"):                               # ── TRADE_REPLAY_WATCH_20261021 ── spot-only fill\n',
         '        for sym, its in by_sym.items():\n            t = next((x for x in its if x.get("token")), its[0])\n            days = sorted({d for x in its for d in _sessions(RC.ist_date(x["entry_ts"]), min(RC.ist_date(x["exit_ts"] or _now_ts()), today))})\n            if not days:\n'),
        ('            sym = t["tradingsymbol"]\n            if sym in seen:\n                continue\n            seen.add(sym)\n            a = RC.ist_date(t["entry_ts"])\n            b = min(RC.ist_date(t["exit_ts"] or _now_ts()), today)\n            days = _sessions(a, b)\n            st = _day_stats(c, "tradingsymbol=?", (sym,), RC.day_start(a), RC.day_start(b) + 86400)\n',
         '            span = (RC.day_start(days[0]), RC.day_start(days[-1]) + 86400)\n            st = _day_stats(c, "tradingsymbol=?", (sym,), *span)\n            if own and any(st.get(d, -1) < COMPLETE_MOD for d in days):   # ── REPLAY_OWN_INDEX_20261228 ──\n                try:\n                    _older_fills(c, sym, *span)\n                except Exception as e:                       # that file is only a help: Kite is asked all the same\n                    notes.append(f"NIFTY\'s recorder could not be read for {sym} ({type(e).__name__})")\n                st = _day_stats(c, "tradingsymbol=?", (sym,), *span)\n'),
        ('            need = _needed(st, days, sym, today)\n            if not need:\n',
         '            need = _needed(st, days, sym, today)\n            before = [d for d in days if d < today and d not in st and d not in need]\n            if own and before:                               # asked for once already; the chart goes on saying why it is empty\n                notes.append(gone(sym, before))\n            if not need:\n'),
        ('                notes.append(f"{sym}: not in the corpus for {\', \'.join(d.isoformat() for d in need[:3])}"\n',
         '                notes.append(gone(sym, need) if own else     # ── REPLAY_OWN_INDEX_20261228 ──\n                             f"{sym}: not in the corpus for {\', \'.join(d.isoformat() for d in need[:3])}"\n'),
        ('            idk = "SPOT:NIFTY" if ident[3] == "SPOT" else ident[2]\n',
         '            idk = f"SPOT:{ident[1]}" if ident[3] == "SPOT" else ident[2]\n'),
        ('                rows, err = _kite_rows(kite, ftok, lo_d, hi_d)\n                if err and not rows:\n',
         '                rows, err = _kite_rows(kite, ftok, lo_d, hi_d)\n                if own and not rows and hi_d < today and ident[3] != "SPOT" and (not err or "token" in err.lower()):   # ── REPLAY_OWN_INDEX_20261228 ──\n                    notes.append(gone(label, [d for d in need if lo_d <= d <= hi_d]))\n                if err and not rows:\n'),
        ('            notes.append("added from Kite to the recorder: " + ", ".join(got))   # ── DATA_RECORDER_20261029 ──\n',
         '            notes.append(("added from Kite: " if own else "added from Kite to the recorder: ") + ", ".join(got))   # ── DATA_RECORDER_20261029 ──\n'),
        ('    try:\n        if ident == SPOT_IDENT:\n            from app.marketdata.market_indices_state import MarketIndicesState as M\n',
         '    try:\n        if ident.startswith("SPOT:"):   # ── REPLAY_OWN_INDEX_20261228 ── the chart\'s own index\n            from app.marketdata.market_indices_state import MarketIndicesState as M\n'),
        ('            px = M._ltp.get("NIFTY")\n',
         '            px = M._ltp.get(ident[5:])\n'),
        ('            mts = M._ltp_ws_ts.get("NIFTY")\n',
         '            mts = M._ltp_ws_ts.get(ident[5:])\n'),
        ('def _forming(path: str, idents: Dict[str, dict], now: int) -> Tuple[List[tuple], Dict[str, dict]]:\n',
         'def _forming(path: str, idents: Dict[str, dict], now: int, own: Optional[str] = None) -> Tuple[List[tuple], Dict[str, dict]]:\n'),
        ('    c = _ro(path)   # ── DATA_RECORDER_20261029 ── corpus ∪ recorder (the last stored bar may be in either)\n',
         '    c = _ro(path, own=own)   # ── DATA_RECORDER_20261029 ── corpus ∪ recorder (the last stored bar may be in either)\n'),
        ('            if ident == SPOT_IDENT:\n',
         '            if ident.startswith("SPOT:"):\n                und = ident[5:]\n'),
        ('                               "underlying=\'NIFTY\' AND instrument_type=\'SPOT\' LIMIT 1").fetchone()\n                tok, sym = (sp[0], sp[1]) if sp else (SPOT_KITE_TOKEN, SPOT_FALLBACK_SYMBOL)\n                last = c.execute("SELECT MAX(ts) FROM backtest_candles_1m WHERE underlying=\'NIFTY\' AND expiry=\'\' "\n                                 "AND instrument_type=\'SPOT\' AND ts>=? AND ts<?", (day0, day0 + 86400)).fetchone()[0]\n                ident_row = (int(tok), "NIFTY", sym, "SPOT", 0.0, "")\n',
         '                               "underlying=? AND instrument_type=\'SPOT\' LIMIT 1", (und,)).fetchone()\n                tok, sym = (sp[0], sp[1]) if sp else OWN_INDEX.get(und, (SPOT_KITE_TOKEN, SPOT_FALLBACK_SYMBOL))\n                last = c.execute("SELECT MAX(ts) FROM backtest_candles_1m WHERE underlying=? AND expiry=\'\' "\n                                 "AND instrument_type=\'SPOT\' AND ts>=? AND ts<?", (und, day0, day0 + 86400)).fetchone()[0]\n                ident_row = (int(tok), und, sym, "SPOT", 0.0, "")\n'),
        ('    sp = info.get(SPOT_IDENT) or {}\n',
         '    sp = next((v for k, v in info.items() if k.startswith("SPOT:")), None) or {}\n'),
        ('# ── SNX_V1_20261228 ── Sphinx: its Settings name no index, and Sensex stands in a file of its own beside backtest.db\ndef _sensex(sid: str) -> Optional[str]:\n',
         '# ── REPLAY_OWN_INDEX_20261228 ── Sphinx and Beacon: their Settings name no index, and its candles stand in a file of their own\ndef _own_index(sid: str) -> Optional[str]:\n'),
        ('    return "SENSEX" if (OV.UNDERLYING_SOURCE.get(sid) or {}).get("underlying") == "SENSEX" else None\n',
         '    return (OV.UNDERLYING_SOURCE.get(sid) or {}).get("corpus")\n\n\ndef own_file(underlying: str) -> Optional[str]:\n    """Where the replay keeps what Kite gave for this index; None for NIFTY, which has the recorder."""\n    return str(Path(RC.runs_db_path()).parent / "replay" / f"{underlying}.db") if underlying in OWN_INDEX else None\n'),
        ('def _index_file(underlying: str) -> str:\n',
         'def _index_file(sid: str) -> str:\n    """The file replay_core reads for this strategy: the download of its own index when there is one, else backtest.db."""\n'),
        ('    own = Path(main).parent / "corpus" / "SENSEX.db"\n    return str(own) if underlying == "SENSEX" and own.exists() else main\n',
         '    own = Path(main).parent / "corpus" / f"{_own_index(sid)}.db"\n    return str(own) if own.exists() else main\n'),
        ('    underlying = str(cfg.get("underlying") or _sensex(sid) or "NIFTY").upper()   # ── SNX_V1_20261228 ── _sensex\n',
         '    underlying = str(_own_index(sid) or cfg.get("underlying") or "NIFTY").upper()   # ── REPLAY_OWN_INDEX_20261228 ──\n'),
        ('        D = prev[-1] if prev else today\n    notes: List[str] = []\n',
         '        D = prev[-1] if prev else today\n    path, own = _index_file(sid), own_file(underlying)   # ── REPLAY_OWN_INDEX_20261228 ──\n    notes: List[str] = []\n'),
        ('        notes += ensure_candles([ghost_fill], underlying)\n    path = _index_file(underlying)   # ── SNX_V1_20261228 ──\n',
         '        notes += ensure_candles([ghost_fill], underlying, main=path)\n'),
        ('        c = _ro(path, underlying)   # ── DATA_RECORDER_20261029 ── corpus ∪ recorder\n',
         '        c = _ro(path, underlying, own)   # ── DATA_RECORDER_20261029 ── corpus ∪ recorder\n'),
        ('           "date_from": None, "date_to": None, "trades": [ghost], "groups": [[ghost]], "window_until_ts": end_ts}\n',
         '           "date_from": None, "date_to": None, "trades": [ghost], "groups": [[ghost]], "window_until_ts": end_ts, "own_candles": own}\n'),
        ('    if live_now and _drawn(sid, underlying) == "NIFTY":   # ── LIVE_CHART_FIX_20261228 ── SPOT_IDENT is NIFTY\'s price, never drawn on a Sensex or a BankNifty chart\n        _TRACKER.touch([SPOT_IDENT])\n        f_rows, info = _forming(path, {SPOT_IDENT: {}}, now)\n',
         '    if live_now and _drawn(sid, underlying) == underlying:   # ── LIVE_CHART_FIX_20261228 ── the price of the index that is drawn, never another\'s\n        spot = f"SPOT:{underlying}"\n        _TRACKER.touch([spot])\n        f_rows, info = _forming(path, {spot: {}}, now, own)\n'),
        ('        out["notes"].insert(1, f"{sid} decides on the option premium or the clock, not on spot indicators — "\n                               "the watch chart shows spot only")\n',
         '        out["notes"].insert(1, f"the chart shows {underlying} only; {sid}\'s own lines are not drawn on it" if _own_index(sid) else   # ── REPLAY_OWN_INDEX_20261228 ──\n                            f"{sid} decides on the option premium or the clock, not on spot indicators — "\n                            "the watch chart shows spot only")\n'),
        ('    underlying = str(cfg.get("underlying") or legs[0].get("underlying") or "NIFTY").upper()\n',
         '    underlying = str(_own_index(sid) or cfg.get("underlying") or legs[0].get("underlying") or "NIFTY").upper()   # ── REPLAY_OWN_INDEX_20261228 ──\n'),
        ('    cfg["underlying"] = underlying\n\n    notes: List[str] = []\n    if fill:\n',
         '    cfg["underlying"] = underlying\n\n    path, own = _index_file(sid), own_file(underlying)   # ── REPLAY_OWN_INDEX_20261228 ──\n    notes: List[str] = []\n    if fill:\n'),
        ('        notes += ensure_candles(legs, underlying, prev_sessions=prev_n)\n',
         '        notes += ensure_candles(legs, underlying, prev_sessions=prev_n, main=path)\n'),
        ('           "window_until_ts": (_now_ts() if open_legs else None)}\n',
         '           "window_until_ts": (_now_ts() if open_legs else None), "own_candles": own}\n'),
        ('        if underlying == "NIFTY":\n            idents = {SPOT_IDENT: {}, **idents}\n',
         '        if underlying == "NIFTY" or _own_index(sid):\n            idents = {f"SPOT:{underlying}": {}, **idents}\n'),
        ('        f_rows, info = _forming(RC.runs_db_path(), idents, now)\n',
         '        f_rows, info = _forming(path, idents, now, own)\n'),
        ('                       "session": live_session(now) if open_legs else None}\n    return out\n',
         '                       "session": live_session(now) if open_legs else None}\n    return out\n\n\n# ─────────────────────────────────────────────────────────────────────\n# ── REPLAY_OWN_INDEX_20261228 ── after the close: the candles of Beacon\'s and Sphinx\'s trades while Kite still gives them\n# ─────────────────────────────────────────────────────────────────────\ndef keep_job() -> List[str]:\n    """Kite has no minutes of an expired contract, and nothing records BankNifty\'s and Sensex\'s options. So after the close the candles of the\n    trades of the last days are fetched without waiting for somebody to open their chart. Never raises."""\n    said: List[str] = []\n    try:\n        lo, meta = RC.day_start(_today()) - KEEP_DAYS * 86400, _Meta(RC.runs_db_path())\n        legs: Dict[str, List[dict]] = {}\n        for scope in SCOPES:\n            for r in load_rows(scope):\n                sid = _sid_of(r, scope)\n                if not _own_index(sid):\n                    continue\n                t = to_trade(r, scope, meta)\n                if t and not t["stale"] and (t["exit_ts"] is None or t["exit_ts"] >= lo):\n                    legs.setdefault(sid, []).append(t)\n        for sid, ts in legs.items():\n            said += ensure_candles(ts, _own_index(sid), main=_index_file(sid))\n    except Exception as e:\n        said.append(f"stopped: {type(e).__name__}: {str(e)[:120]}")\n    if said:\n        from app.event_bus.audit_logger import write_audit_log\n        write_audit_log("[REPLAY] candles kept: " + " | ".join(said))\n    return said\n'),
    ],
    'backend/app/backtest/replay/replay_core.py': [
        ('    def __init__(self, path: str, underlying: str):\n',
         '    def __init__(self, path: str, underlying: str, own: Optional[str] = None):   # ── REPLAY_OWN_INDEX_20261228 ── own: live_replay.own_file\n'),
        ('            self.c = open_union_ro(path, self.underlying)\n',
         '            self.c = open_union_ro(path, self.underlying, own)\n'),
        ('    corpus = Corpus(str(_own) if _own and _own.exists() else corpus_db_path(underlying), underlying)\n',
         '    corpus = Corpus(str(_own) if _own and _own.exists() else corpus_db_path(underlying), underlying, run.get("own_candles"))   # ── REPLAY_OWN_INDEX_20261228 ──\n'),
    ],
    'backend/app/recorder/rec_db.py': [
        ('def open_union_ro(main_path, underlying: str = UNDERLYING) -> sqlite3.Connection:\n',
         'def open_union_ro(main_path, underlying: str = UNDERLYING, rec_path=None) -> sqlite3.Connection:\n'),
        ('    Any attach failure falls back to the plain corpus connection."""\n',
         '    Any attach failure falls back to the plain corpus connection.\n    rec_path (── REPLAY_OWN_INDEX_20261228 ──, the Trade Replay only): this file instead, for any index."""\n'),
        ('    if (underlying or UNDERLYING).upper() != UNDERLYING:\n',
         '    if rec_path is None and (underlying or UNDERLYING).upper() != UNDERLYING:\n'),
        ('    rp = db_path_for(main_path)\n',
         '    rp = Path(str(rec_path)) if rec_path else db_path_for(main_path)\n'),
        ('def open_fill(main_path) -> sqlite3.Connection:\n',
         'def open_fill(main_path, rec_path=None) -> sqlite3.Connection:\n'),
        ('    main.backtest_candles_1m (main = the recorder here)."""\n    conn = connect(db_path_for(main_path))\n',
         '    main.backtest_candles_1m (main = the recorder here). rec_path: see open_union_ro."""\n    conn = connect(rec_path or db_path_for(main_path))\n'),
    ],
    'backend/app/utils/test_snx_places.py': [
        ('        def historical_data(self, token, *a, **k):\n            asked.append(token)\n',
         '        def historical_data(self, instrument_token, *a, **k):\n            asked.append(instrument_token)\n'),
        ('    LR._read_ltp = lambda ident: (26111.0, float(at(28, 10, 15))) if ident == LR.SPOT_IDENT else (412.5, float(at(28, 10, 15)))\n',
         '    LR._read_ltp = lambda ident: (26111.0, float(at(28, 10, 15))) if ident == LR.SPOT_IDENT else (412.5, float(at(28, 10, 15))) if not ident.startswith("SPOT:") else None\n'),
        ('        check("TC-SNXP-0037", "opening the chart of a Sphinx trade writes no Sensex candle into the NIFTY recorder and asks Kite for nothing; the chart says what it is drawn from",\n              not asked and not put and any("Sensex download" in x for x in notes), (asked, put, notes))\n',
         '        dl = sqlite3.connect(BT_DB.parent / "corpus" / "SENSEX.db").execute("SELECT COUNT(*) FROM backtest_candles_1m").fetchone()[0]\n        check("TC-SNXP-0037", "opening the chart of a Sphinx trade asks Kite for the Sensex and the option, and writes no Sensex candle into the NIFTY recorder or the download",   # ── REPLAY_OWN_INDEX_20261228 ──\n              {265, 777} == set(asked) and not put and dl == 750, (asked, put, dl, notes))\n'),
        ('              ok and closes == {85001} and w["live"]["spot_ltp"] is None and not [o for o in w["spot"]["overlays"] if o.get("kind") == "live"],\n',
         '              ok and closes <= {85001, 405} and 85001 in closes and w["live"]["spot_ltp"] is None and not [o for o in w["spot"]["overlays"] if o.get("kind") == "live"],\n'),
    ],
    'frontend/scripts/test_ui_check.mjs': [
        ('import StatusBar from "./components/StatusBar.jsx";\nimport { MarketDataContext } from "./context/MarketDataContext.jsx";\n',
         'import StatusBar from "./components/StatusBar.jsx";\nimport { LiveStrip } from "./components/replay/TradeReplay.jsx";\nimport { MarketDataContext } from "./context/MarketDataContext.jsx";\n'),
        ('const PART = { CalmHero, StrategyCard, ClosedRecent, ReloadNotice, StatusBar, MobilePnLStrip };\n',
         'const PART = { CalmHero, StrategyCard, ClosedRecent, ReloadNotice, StatusBar, MobilePnLStrip, LiveStrip };\n'),
        ('\nconsole.log(`\\n${pass} passed, ${fail} failed`);\n',
         '\n// 7 ── REPLAY_OWN_INDEX_20261228 ── the live line of a chart names the index whose price it shows\nfor (const [underlying, spot_ltp, want] of [["SENSEX", 82222, "SENSEX 82222.00"], ["BANKNIFTY", 63011.5, "BANKNIFTY 63011.50"], ["NIFTY", 25333, "NIFTY 25333.00"], [undefined, 25333, "NIFTY 25333.00"]]) {\n  const p = await draw("LiveStrip", { live: { active: true, now_ts: NOW / 1000, spot_ltp, legs: [] }, okAt: NOW, nowMs: NOW, underlying });\n  check("TC-UICHK-0040", `${underlying || "no name given"}: ${want}`, p.q("[data-live-index]")?.textContent.trim() === want, p.text()); p.done(); }\n\nconsole.log(`\\n${pass} passed, ${fail} failed`);\n'),
    ],
    'frontend/src/components/replay/TradeReplay.jsx': [
        ('function LiveStrip({ live, okAt, nowMs, viewSym, extra = null }) {   // ── TRADE_REPLAY_METER_20261030 ── extra = meter chip\n',
         'export function LiveStrip({ live, okAt, nowMs, viewSym, underlying = "NIFTY", extra = null }) {   // ── REPLAY_OWN_INDEX_20261228 ── underlying: whose price it is ── TRADE_REPLAY_METER_20261030 ── extra = meter chip\n'),
        ('      {live.spot_ltp != null && <span>NIFTY <span style={{ color: COLOR.ink }}>{Number(live.spot_ltp).toFixed(2)}</span></span>}\n',
         '      {live.spot_ltp != null && <span data-live-index>{underlying} <span style={{ color: COLOR.ink }}>{Number(live.spot_ltp).toFixed(2)}</span></span>}\n'),
        ('            {data?.live && <LiveStrip live={data.live} okAt={liveOkAt} nowMs={clock} viewSym={vSym} extra={chip} />}\n',
         '            {data?.live && <LiveStrip live={data.live} okAt={liveOkAt} nowMs={clock} viewSym={vSym} underlying={data.underlying} extra={chip} />}\n'),
    ],
}
NEW = {
    'backend/app/backtest/replay/test_replay_own_index.py': '# backend/app/backtest/replay/test_replay_own_index.py\n#\n# ── REPLAY_OWN_INDEX_20261228 ── (TD-398, DEF-379) TC-RPLV-0002 … 0020. The replay of a Beacon (BankNifty) and of a Sphinx (Sensex) trade\n# showed no candle: the charts read the Dhan downloads alone, and those end on the day somebody last made one. Throw-away HOME, a fake Kite,\n# downloads that end on Thu 24 Dec 2026, trades on Mon 28 Dec.\n#\n#   cd backend && PYTHONPATH=$PWD python3 app/backtest/replay/test_replay_own_index.py\nimport hashlib\nimport os\nimport sqlite3\nimport sys\nimport tempfile\nfrom datetime import date, datetime, timedelta, timezone\nfrom pathlib import Path\n\nTMP = Path(tempfile.mkdtemp(prefix="replay_own_"))\nos.environ["HOME"] = str(TMP)\nIST = timezone(timedelta(hours=5, minutes=30))\nFAILS, N = [], [0]\n\n\ndef check(tc, name, ok, seen=""):\n    N[0] += 1\n    print(f"  {\'PASS\' if ok else \'FAIL\'}  {tc} {name}" + ("" if ok else f"  [{str(seen)[:500]}]"))\n    if not ok:\n        FAILS.append(tc)\n\n\ndef at(d, h, m, s=0):\n    return int(datetime(2026, 12, d, h, m, s, tzinfo=IST).timestamp())\n\n\nimport app.backtest.backfill.kite_backfill as KB           # noqa: E402\nfrom app.backtest.replay import live_replay as LR          # noqa: E402\nfrom app.backtest.replay import replay_core as RC          # noqa: E402\nfrom app.recorder import rec_db as RD                      # noqa: E402\n\nKB.THROTTLE_S = 0.0\nHOMEDIR = TMP / "bt"\nDB, CORPUS = HOMEDIR / "backtest.db", HOMEDIR / "corpus"\nCORPUS.mkdir(parents=True)\nRC.runs_db_path = lambda: str(DB)\nBN, BN_OLD, BN_GONE, SX, NF = "BANKNIFTY26DEC63200PE", "BANKNIFTY26DEC62600CE", "BANKNIFTY26DEC61000CE", "SENSEX26D3182000CE", "NIFTY26D2926000CE"\nTOKENS = {BN: 11, SX: 12, NF: 13}\nLEVEL = {260105: 62900.0, 265: 82100.0, 256265: 25300.0, 11: 480.0, 12: 410.0, 13: 90.0}\n\n\ndef candles(path, rows):\n    c = sqlite3.connect(path)\n    c.execute("CREATE TABLE IF NOT EXISTS backtest_candles_1m (instrument_token INTEGER, ts INTEGER, underlying TEXT, tradingsymbol TEXT, instrument_type TEXT, strike REAL,"\n              " expiry TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER, oi INTEGER, PRIMARY KEY(instrument_token, ts))")\n    c.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?,?,?,?,?,0,0)", rows)\n    c.commit()\n    c.close()\n\n\ndef day(tok, und, sym, typ, d, level, strike=0.0, exp=""):\n    return [(tok, at(d, 9, 15) + 60 * i, und, sym, typ, strike, exp, level, level + 5, level - 5, level + 1) for i in range(375)]\n\n\ncandles(DB, [r for d in (22, 23, 24) for r in day(1, "NIFTY", "NIFTYSPOT", "SPOT", d, 25000.0)])\ncandles(CORPUS / "BANKNIFTY.db", [r for d in (23, 24) for r in day(260105, "BANKNIFTY", "BANKNIFTYSPOT", "SPOT", d, 62000.0)])\ncandles(CORPUS / "SENSEX.db", [r for d in (23, 24) for r in day(265, "SENSEX", "SENSEXSPOT", "SPOT", d, 82000.0)])\n\n\nclass Kite:\n    def __init__(self):\n        self.asked, self.down, self.dead = [], False, None\n\n    def historical_data(self, instrument_token, from_date, to_date, interval, **k):\n        self.asked.append((instrument_token, from_date[:10], to_date[:10]))\n        if instrument_token == 999:                          # an expired contract: its row still carries the token\n            if self.dead:\n                raise RuntimeError(self.dead)\n            return []\n        if self.down:\n            raise RuntimeError("no connection")\n        a, b = (int(datetime.fromisoformat(x).replace(tzinfo=IST).timestamp()) for x in (from_date, to_date))\n        lv, out, d = LEVEL[instrument_token], [], date.fromisoformat(from_date[:10])\n        while d <= date.fromisoformat(to_date[:10]):\n            if d.weekday() < 5 and d != date(2026, 12, 25):\n                for i in range(390 if instrument_token < 100 else 375):\n                    ts = RC.day_start(d) + (555 + i) * 60\n                    if a <= ts <= b and ts <= NOW[0]:\n                        out.append({"date": datetime.fromtimestamp(ts, IST), "open": lv, "high": lv + 3, "low": lv - 3, "close": lv + i % 7, "volume": 10, "oi": 1})\n            d += timedelta(days=1)\n        return out\n\n\nK = Kite()\nNOW = [at(28, 18, 0)]\nPX = {}\nREAL_LTP, REAL_DUMP = LR._read_ltp, LR._dump_by_sym\nLR._kite = lambda: K\nLR._now_ts = lambda: NOW[0]\nLR._TRACKER_THREAD = False\nLR._read_ltp = lambda ident: (PX[ident], float(NOW[0])) if ident in PX else None\nLR._sessions = lambda a, b: [a + timedelta(days=i) for i in range((b - a).days + 1) if (a + timedelta(days=i)).weekday() < 5 and a + timedelta(days=i) != date(2026, 12, 25)]\nLR._dump_by_sym = lambda: {s: {"token": t, "underlying": None, "instrument_type": None, "strike": 0.0, "expiry": ""} for s, t in TOKENS.items()}\nROWS = []\nLR.load_rows = lambda scope: list(ROWS) if scope == "trades" else []\n\n\ndef row(key, sid, sym, a, b):\n    gid = {"BB_V3": "BB3", "SNX_V1": "SNX"}.get(sid)          # as their managers write it: the same on every trade\n    return {"paper_trade_id": key, "strategy_name": sid, "symbol": sym, "trade_mode": "PAPER", "trade_direction": "LONG", "qty": 30, "entry_time": a, "entry_price": 400.0,\n            "exit_time": b, "exit_price": 420.0 if b else None, "exit_reason": "EOD" if b else None, "sl_price": 340.0, "state": "CLOSED" if b else "OPEN", "group_id": gid}\n\n\ndef fresh():\n    LR._CHECKED.clear(), LR._TODAY_AT.clear(), K.asked.clear()\n\n\ndef marks():\n    """Every file the engines and the backtests read, as it is."""\n    out = {}\n    for p in (DB, CORPUS / "BANKNIFTY.db", CORPUS / "SENSEX.db"):\n        out[p.name] = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None\n    r = HOMEDIR / "recorder" / "NIFTY.db"\n    out["recorder"] = sqlite3.connect(r).execute("SELECT COUNT(*) FROM backtest_candles_1m").fetchone()[0] if r.exists() else 0\n    return out\n\n\ndef full(o, sym, dd):\n    """Every minute of these days once, 09:15 to 15:29, on the index and on the contract\'s own days."""\n    want = [at(d, 9, 15) + 60 * i for d in dd for i in range(375)]\n    return [b[0] for b in o["spot"]["bars"]] == want and [b[0] for b in o["legs_bars"].get(sym, [])] == want\n\n\nbefore = marks()\nprint("── 1. a trade after the last download")\nROWS[:] = [row("b1", "BB_V3", BN, at(28, 9, 17), at(28, 15, 21))]\no = LR.build_live_replay("trades", "b1")\ncheck("TC-RPLV-0002", "Beacon: BankNifty and the option stand there minute by minute, with Kite\'s prices",\n      o.get("ok") and full(o, BN, [28]) and o["spot"]["bars"][3][4] == 62903.0 and o["legs_bars"][BN][3][4] == 483.0 and o["underlying"] == "BANKNIFTY", (o.get("error"), o.get("notes")))\ncheck("TC-RPLV-0002", "… the entry and the exit know the index at that minute, and no note says that candles are missing",\n      o.get("ok") and [m["spot"] for m in o["markers"]] == [62900.0, 62902.0] and not [n for n in o["notes"] if "no spot bars" in n or "corpus" in n], (o.get("markers"), o.get("notes")))\nROWS.append(row("s1", "SNX_V1", SX, at(28, 9, 18), at(28, 14, 11)))\no = LR.build_live_replay("trades", "s1")\ncheck("TC-RPLV-0003", "Sphinx: the same for the Sensex and its option",\n      o.get("ok") and full(o, SX, [28]) and o["spot"]["bars"][3][4] == 82103.0 and o["legs_bars"][SX][3][4] == 413.0 and o["underlying"] == "SENSEX", (o.get("error"), o.get("notes")))\ncheck("TC-RPLV-0004", "the downloads and NIFTY\'s recorder are as they were: the Sphinx engine and the backtests count their days", marks() == before, (before, marks()))\nK.asked.clear()\na, b = LR.build_live_replay("trades", "b1"), LR.build_live_replay("trades", "s1")\ncheck("TC-RPLV-0005", "opened again: the same chart, and Kite is asked only for the running day, at most every 30 seconds",\n      full(a, BN, [28]) and full(b, SX, [28]) and not K.asked, K.asked)\n\nprint("── 2. the strategy\'s chart without a trade")\nROWS.clear()\nfor sid, level, label in (("BB_V3", 62900.0, "BANKNIFTY"), ("SNX_V1", 82100.0, "SENSEX")):\n    w = LR.build_watch(sid)\n    got = [x[0] for x in w["spot"]["bars"]] if w.get("ok") else []\n    check("TC-RPLV-0006", f"{label}: the last session and today, both whole",\n          got == [at(d, 9, 15) + 60 * i for d in (24, 28) for i in range(375)] and not w["watch"]["stale_day"] and w["spot"]["bars"][-1][4] >= level, (w.get("error"), len(got), w.get("notes")))\n\nprint("── 3. during trading hours")\nNOW[0] = at(29, 11, 0, 30)\nLR.live_session = lambda now=None: True\nPX.update({"SPOT:NIFTY": 25333.0, "SPOT:BANKNIFTY": 63011.0, "SPOT:SENSEX": 82222.0, BN: 501.0, SX: 433.0})\nfor sid, sym, px, opx in (("BB_V3", BN, 63011.0, 501.0), ("SNX_V1", SX, 82222.0, 433.0)):\n    fresh()\n    ROWS[:] = []\n    w = LR.build_watch(sid, live=True)\n    line = [x["value"] for x in w["spot"]["overlays"] if x.get("kind") == "live"] if w.get("ok") else None\n    check("TC-RPLV-0007", f"{sid} without a trade: the running minute and the live price are its own index\'s, not NIFTY\'s",\n          w.get("ok") and w["live"]["spot_ltp"] == px and line == [px] and w["spot"]["bars"][-1][0] == at(29, 11, 0) and w["spot"]["bars"][-1][4] == px, (w.get("error"), w.get("live"), line))\n    ROWS[:] = [row("o1", sid, sym, at(29, 9, 40), None)]\n    o = LR.build_live_replay("trades", "o1", live=True)\n    check("TC-RPLV-0008", f"{sid} with an open trade: both charts run on to the minute of now",\n          o.get("ok") and o["live"]["active"] and o["live"]["spot_ltp"] == px and o["spot"]["bars"][-1][0] == o["legs_bars"][sym][-1][0] == at(29, 11, 0)\n          and o["legs_bars"][sym][-1][4] == opx and len(o["spot"]["bars"]) == 106, (o.get("error"), o.get("live"), o.get("notes")))\n    left = sqlite3.connect(f"file:{LR.own_file(o[\'underlying\'])}?mode=ro", uri=True).execute("SELECT MAX(ts) FROM backtest_candles_1m").fetchone()[0]\n    check("TC-RPLV-0008", "… and the running minute is never stored", left < at(29, 11, 0), left)\nLR.live_session = lambda now=None: False\nNOW[0] = at(30, 18, 0)\n\nprint("── 4. the option has expired")\nSAYS = f"{BN_GONE}: no candles for 2026-12-28. Kite has none of an option that has expired; a Backfill of BANKNIFTY that reaches the day brings them"\n# a BankNifty chart opened in an older version left the contract\'s minutes in NIFTY\'s recorder\nc = RD.connect(RD.db_path_for(DB))\nRD.write_candles(c, [r + (0, 0) for r in day(77, "BANKNIFTY", BN_OLD, "CE", 28, 300.0, 62600.0, "2026-12-29")])\nc.commit()\nc.close()\nfresh()\nROWS[:] = [row("b2", "BB_V3", BN_OLD, at(28, 9, 17), at(28, 15, 21)), row("b3", "BB_V3", BN_GONE, at(28, 9, 17) + 7200, at(28, 15, 21))]\no = LR.build_live_replay("trades", "b2")\ncheck("TC-RPLV-0009", "its minutes, stored where no chart looked, are taken over", o.get("ok") and full(o, BN_OLD, [28]) and o["legs_bars"][BN_OLD][0][1] == 300.0, (o.get("error"), o.get("notes")))\no = LR.build_live_replay("trades", "b3")\ncheck("TC-RPLV-0010", "nobody has them: the index is drawn, and the chart says why the option is not",\n      o.get("ok") and len(o["spot"]["bars"]) == 375 and not o["legs_bars"][BN_GONE] and len([n for n in o["notes"] if SAYS in n]) == 1, (o.get("error"), o.get("notes")))\nROWS[1]["token"] = 999                                         # as the app\'s own rows have it\nfor K.dead, what in ((None, "nothing"), ("invalid token", "\'invalid token\'")):\n    fresh()\n    said = [[n for n in LR.build_live_replay("trades", "b3")["notes"] if SAYS in n] for _ in range(2)]\n    check("TC-RPLV-0010", f"… also when the row still carries the contract\'s token and Kite answers {what}; opened again it still says so, once", [len(x) for x in said] == [1, 1], said)\nK.dead = None\n\nprint("── 5. a later download reaches that day")\ncandles(CORPUS / "BANKNIFTY.db", day(260105, "BANKNIFTY", "BANKNIFTYSPOT", "SPOT", 28, 62950.0) + day(9000000001, "BANKNIFTY", BN, "PE", 28, 490.0, 63200.0, "2026-12-29"))\nfresh()\nROWS[:] = [row("b1", "BB_V3", BN, at(28, 9, 17), at(28, 15, 21))]\no = LR.build_live_replay("trades", "b1")\ncheck("TC-RPLV-0011", "the download\'s candles are shown, each minute once", o.get("ok") and full(o, BN, [28]) and o["spot"]["bars"][3][4] == 62951.0 and o["legs_bars"][BN][3][4] == 491.0, (o.get("error"), o.get("notes")))\n\nprint("── 6. a stored backtest")\nrun = {"run_id": "r", "strategy_id": "SNX_V1", "underlying": "SENSEX", "config": {}, "date_from": "2026-12-23", "date_to": "2026-12-28",\n       "trades": [{"id": 1, "tradingsymbol": SX, "instrument_type": "CE", "strike": 82000.0, "expiry": "2026-12-31", "direction": "LONG", "qty": 200, "entry_ts": at(28, 9, 18),\n                   "entry_price": 400.0, "exit_ts": at(28, 14, 11), "exit_price": 420.0, "pnl": 4000.0, "net_pnl": 3800.0, "charges": 200.0}]}\no = RC.build_replay_for(run, 1)\ncheck("TC-RPLV-0012", "its chart is drawn from the download only, never from the replay\'s own file", o.get("ok") and not o["spot"]["bars"] and not o["legs_bars"][SX], (o.get("error"), o.get("notes")))\n\nprint("── 7. after the close: the candles are kept without anybody opening a chart")\nfor p in (HOMEDIR / "replay").glob("*"):\n    p.unlink()\nNOW[0] = at(28, 15, 52)\nfresh()\nmine = [row("k1", "SNX_V1", SX, at(28, 9, 18), at(28, 14, 11)), row("k2", "SNX_V1", SX, at(28, 15, 15), None), row("k3", "EMC_V1", NF, at(28, 9, 18), at(28, 14, 11))]\nROWS[:] = mine\nsaid = LR.keep_job()\nown = LR.own_file("SENSEX")\nn = sqlite3.connect(own).execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE tradingsymbol=?", (SX,)).fetchone()[0]\ncheck("TC-RPLV-0013", "today\'s Sphinx trades: every minute of the option is there, open trade or closed; a NIFTY strategy\'s is left to the recorder",\n      n >= 375 and {x[0] for x in K.asked} == {265, 12}, (said, n, K.asked))\nNOW[0] = at(31, 18, 0)\nTOKENS.pop(SX)\nfresh()\no = LR.build_live_replay("trades", "k1")\ncheck("TC-RPLV-0013", "… so its chart is whole after the contract has expired", o.get("ok") and full(o, SX, [28]), (o.get("error"), o.get("notes")))\nfresh()\nROWS[:] = [row("k3", "EMC_V1", NF, at(28, 9, 18), at(28, 14, 11)), row("k4", "BB_V3", BN, at(15, 9, 18), at(15, 14, 11))]\ncheck("TC-RPLV-0014", "no trade of the two in the last seven days: Kite is not asked at all", LR.keep_job() == [] and not K.asked, K.asked)\nROWS[:] = [row("k5", "BB_V3", BN, at(31, 9, 18), at(31, 14, 11))]\nK.down = True\nsaid = LR.keep_job()\nK.down = False\nLR.load_rows = lambda scope: 1 / 0\ncheck("TC-RPLV-0014", "Kite does not answer, or the trades cannot be read: a line in the log, never an error", any("failed" in s for s in said) and any("ZeroDivisionError" in s for s in LR.keep_job()), said)\nLR.load_rows = lambda scope: list(ROWS) if scope == "trades" else []\napi = (Path(__file__).resolve().parents[2] / "api_server.py").read_text(encoding="utf-8")\ncheck("TC-RPLV-0014", "the app starts that job on weekdays after the close", \'keep_job, trigger="cron", day_of_week="mon-fri", hour="15-16", minute=52\' in api)\n\nprint("── 8. a machine that never made a download")\nfor f in ("BANKNIFTY.db", "SENSEX.db"):\n    (CORPUS / f).unlink()\nfor p in (HOMEDIR / "replay").glob("*"):\n    p.unlink()\nNOW[0] = at(28, 18, 0)\nTOKENS[SX] = 12\nfor sid, sym in (("BB_V3", BN), ("SNX_V1", SX)):\n    fresh()\n    ROWS[:] = [row("n1", sid, sym, at(28, 9, 17), at(28, 15, 21))]\n    o, w = LR.build_live_replay("trades", "n1"), LR.build_watch(sid)\n    check("TC-RPLV-0015", f"{sid}: the trade\'s chart and the one without a trade are there all the same",\n          o.get("ok") and full(o, sym, [28]) and w.get("ok") and len(w["spot"]["bars"]) == 750, (o.get("error"), o.get("notes"), w.get("error"), len(w.get("spot", {}).get("bars", []))))\n\nprint("── 9. more than one trade")\nfrom app.engine.bb_v3 import beacon_manager as BM          # noqa: E402\nfrom app.engine.snx_v1 import sphinx_manager as SM         # noqa: E402\ncheck("TC-RPLV-0016", "the group these rows carry in this test is the one the two strategies write", (BM.GROUP, SM.GROUP) == ("BB3", "SNX"), (BM.GROUP, SM.GROUP))\nfor p in (HOMEDIR / "replay").glob("*"):\n    p.unlink()\nNOW[0] = at(31, 18, 0)\nfor sid, sym in (("BB_V3", BN), ("SNX_V1", SX)):\n    fresh()\n    ROWS[:] = [row(f"t{d}", sid, sym, at(d, 9, 17), at(d, 15, 21)) for d in (17, 18, 21, 22, 23, 24, 28, 29, 30, 31)]\n    o = LR.build_live_replay("trades", "t28")\n    check("TC-RPLV-0016", f"{sid}: ten trades in the book, one opened: its chart shows that trade alone, on its own day",\n          o.get("ok") and len(o["group"]["legs"]) == 1 and full(o, sym, [28]) and len(o["markers"]) == 2, (o.get("error"), len(o.get("group", {}).get("legs", [])), o.get("window"), o.get("notes")))\nfor order in (1, -1):\n    for p in (HOMEDIR / "replay").glob("*"):\n        p.unlink()\n    fresh()\n    ROWS[:] = [row("m1", "BB_V3", BN, at(28, 9, 17), at(28, 15, 21)), row("m2", "BB_V3", BN, at(29, 9, 17), at(29, 15, 21)), row("m3", "BB_V3", BN, at(31, 9, 17), None)][::order]\n    LR.keep_job()\n    c = sqlite3.connect(LR.own_file("BANKNIFTY"))\n    have = [r[0][-2:] for r in c.execute("SELECT DISTINCT date(ts,\'unixepoch\',\'+5 hours\',\'+30 minutes\') FROM backtest_candles_1m WHERE tradingsymbol=? ORDER BY 1", (BN,))]\n    c.close()\n    check("TC-RPLV-0017", f"the same option bought on three days ({\'oldest\' if order == 1 else \'newest\'} first in the book): the job keeps each of the three, and not the day between", have == ["28", "29", "31"], have)\n\nold, live = row("w1", "SNX_V1", SX, at(24, 9, 18), at(24, 14, 11)), dict(row("w2", None, BN, at(28, 9, 18), at(28, 14, 11)), strategy_id="BB_V3", trade_id="w2")   # Analytics names them so\nfor p in (HOMEDIR / "replay").glob("*"):\n    p.unlink()\nfresh()\nrows_of, LR.load_rows = LR.load_rows, lambda scope: [old] if scope == "trades" else [live]\nLR.keep_job()\nLR.load_rows = rows_of\ngot = [sqlite3.connect(LR.own_file(u)).execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE tradingsymbol=?", (s,)).fetchone()[0] for u, s in (("SENSEX", SX), ("BANKNIFTY", BN))]\ncheck("TC-RPLV-0017", "a trade that ended seven days ago is still kept, and one that is on the Analytics page only", min(got) >= 375, got)\n\nprint("── 10. NIFTY\'s recorder file is damaged")\nfor p in list((HOMEDIR / "replay").glob("*")) + list((HOMEDIR / "recorder").glob("*")):\n    p.unlink()\n(HOMEDIR / "recorder" / "NIFTY.db").write_bytes(b"no database " * 700)\nfresh()\nROWS[:] = [row("d1", "SNX_V1", SX, at(28, 9, 17), at(28, 15, 21))]\no = LR.build_live_replay("trades", "d1")\ncheck("TC-RPLV-0018", "the charts of the two are there all the same, and a note says what could not be read", o.get("ok") and full(o, SX, [28]) and any("could not be read" in n for n in o["notes"]), (o.get("error"), o.get("notes")))\n\nprint("── 11. the real price reader and contract list")\nfrom app.marketdata.market_indices_state import MarketIndicesState as MI   # noqa: E402\nMI._ltp.update({"NIFTY": 25000.0, "BANKNIFTY": 62000.0, "SENSEX": 82000.0})\ncheck("TC-RPLV-0019", "each index has its own live price", [(REAL_LTP(f"SPOT:{u}") or [None])[0] for u in ("NIFTY", "BANKNIFTY", "SENSEX")] == [25000.0, 62000.0, 82000.0])\nimport pandas as pd                                        # noqa: E402\nimport app.fetcher.zerodha_instruments as ZI               # noqa: E402\nZI.load_instruments_df = lambda *a, **k: pd.DataFrame([{"instrument_token": i, "tradingsymbol": s, "name": n, "segment": g, "instrument_type": "CE", "strike": 1.0, "expiry": date(2026, 12, 31)}\n    for i, s, n, g in ((1, "NIFTY26D2926000CE", "NIFTY", "NFO-OPT"), (2, BN, "BANKNIFTY", "NFO-OPT"), (3, SX, "SENSEX", "BFO-OPT"), (4, "SENSEX5026D3127000CE", "SENSEX50", "BFO-OPT"), (5, "INFY", "INFOSYS", "NSE"))])\nLR._DUMP.update(by_sym=None, at=0.0)\ncheck("TC-RPLV-0020", "the contract list holds NIFTY\'s, BankNifty\'s and the Sensex\'s options, no share and no Sensex 50", {k: v["token"] for k, v in REAL_DUMP().items()} == {"NIFTY26D2926000CE": 1, BN: 2, SX: 3}, REAL_DUMP())\n\nprint(f"\\n{N[0] - len(FAILS)} passed, {len(FAILS)} failed")\nsys.exit(1 if FAILS else 0)\n',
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
print(f"ok {FENCE} applied: Trade Replay shows the candles of Beacon's and Sphinx's trades. Commit the changed files and this script.")
