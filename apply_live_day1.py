#!/usr/bin/env python3
# apply_live_day1.py — fence LIVE_DAY1_20261229 (TD-410)
# 29 Dec 2026: what the independent review of the three changes before it found (SLIP_REPORT, LIVE_TRADES_TABLE, BB3_LIVE), before the first day
# Beacon and Sphinx run with real money.
#   Beacon  The app works on its trade until 15:44 (was 15:31 when it knew of none): an app started at 15:33 finds its open real option and sells it, and
#           after a sale that late the account is still checked for a short. A clock that is set back does not hold up the stop (Sphinx too). A real open
#           trade is taken up before an older paper one (Sphinx too). A contract that Bobbin or Baobab holds on the same account is not bought.
#           OFF and an unreadable trade book: the bell says it (Sphinx too).
#   LIVE rows  A trade in the table trades is closed there also when the view is missing at that start. A trade without a leg name shows none in the
#           broker check's message.
#   Report  The channel gets the report of one day's copy once: "Run now" in Analytics sends it again only when it did not get there.
#   Settings  Beacon's card shows the backtest figures of today's data.
#   New suite: backend/app/engine/bb_v3/test_beacon_orders_router.py (Beacon through the app's own order path, with a stand-in for Zerodha).
# Parent: BB3_LIVE_20261229. Tests: see the TESTS line.
# Run: python3 apply_live_day1.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'LIVE_DAY1_20261229'
PARENTS = {'backend/app/trust/trust_job.py': 'SLIP_REPORT_20261229',
           'backend/app/db/live_rows.py': 'LIVE_TRADES_TABLE_20261229',
           'backend/app/api/closed_recent_routes.py': 'LIVE_TRADES_TABLE_20261229',
           'backend/app/engine/snx_v1/sphinx_manager.py': 'BB3_LIVE_20261229',
           'backend/app/engine/snx_v1/sphinx_orders.py': 'BB3_LIVE_20261229',
           'backend/app/engine/bb_v3/beacon_engine.py': 'BB3_LIVE_20261229',
           'backend/app/engine/bb_v3/beacon_manager.py': 'BB3_LIVE_20261229'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_live_day1.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/engine/bb_v3", "backend/app/engine/snx_v1", "backend/app/db", "backend/app/trust", "backend/app/backtest/replay", "backend/app/api/test_closed_recent_routes.py", "backend/app/api/test_fleet_today_routes.py",
         "E/test_fleet_adversarial.py", "E/test_fleet_live.py", "E/test_safety_layers.py", "scripts/test_settings_fields.py"]
NEED_NPM = [t for t in TESTS if t.endswith(".mjs")]
EDITS = {
    'backend/app/api/closed_recent_routes.py': [
        ('                    d.pop("trade_class", None)                 # the slot names the leg, as before\n                legs.append(_norm(d, book="LIVE", rid=d["trade_id"], open_=d["exit_time"] is None))\n',
         '                    d.pop("trade_class", None)                 # the slot names the leg, as before\n                else:\n                    d.pop("slot", None)                        # ── LIVE_DAY1_20261229 ── here it is only the row\'s id: a trade without a leg name has none\n                legs.append(_norm(d, book="LIVE", rid=d["trade_id"], open_=d["exit_time"] is None))\n'),
    ],
    'backend/app/backtest/replay/test_replay_one_trade.py': [
        ('WORD = {"emc_manager.py": "\'EMC\'", "orb_manager.py": "\'ORB\'", "brk_manager.py": "tag", "beacon_manager.py": "GROUP", "sphinx_manager.py": "GROUP"}\n',
         'WORD = {"emc_manager.py": "\'EMC\'", "orb_manager.py": "\'ORB\'", "brk_manager.py": "tag", "sphinx_manager.py": "self.GROUP"}\nTHROUGH = {"beacon_manager.py"}                             # ── LIVE_DAY1_20261229 ── Beacon\'s manager is Sphinx\'s, with a word of its own\n'),
        ('    t = f.read_text(encoding="utf-8")\n    if not re.search(r"insert_paper_trade|insert_trade|mirror_open", t):\n',
         '    t = f.read_text(encoding="utf-8")\n    if f.name in WORD or f.name in THROUGH:\n        sids[f.name] = re.search(r\'^STRATEGY_ID\\s*=\\s*"(\\w+)"\', t, re.M).group(1)\n    if not re.search(r"insert_paper_trade|insert_trade|mirror_open", t):\n'),
        ('                    seen.setdefault(f.name, set()).add(ast.unparse(k.value))\n    if f.name in WORD:\n        sids[f.name] = re.search(r\'^STRATEGY_ID\\s*=\\s*"(\\w+)"\', t, re.M).group(1)\ncheck("TC-RPLV-0026", "who writes which group is known", seen == {k: {v} for k, v in {**WORD, **PER_TRADE}.items()}, seen)\n',
         '                    seen.setdefault(f.name, set()).add(ast.unparse(k.value))\ncheck("TC-RPLV-0026", "who writes which group is known", seen == {k: {v} for k, v in {**WORD, **PER_TRADE}.items()}, seen)\n'),
    ],
    'backend/app/db/live_rows.py': [
        ('\nimport time\n',
         '\nimport sqlite3\nimport time\n'),
        ('    if ready(conn) and conn.execute("SELECT 1 FROM trades WHERE trade_id = ? AND lots IS NOT NULL", (row_id,)).fetchone():\n        return "trades", "trade_id", "exit_time IS NULL"\n',
         '    try:                                                   # ── LIVE_DAY1_20261229 ── also without the view: a trade that is sold is closed where it stands\n        if conn.execute("SELECT 1 FROM trades WHERE trade_id = ? AND lots IS NOT NULL", (row_id,)).fetchone():\n            return "trades", "trade_id", "exit_time IS NULL"\n    except sqlite3.OperationalError as e:                  # no such column or table: a database that never held one\n        if "no such" not in str(e):\n            raise\n'),
    ],
    'backend/app/db/test_live_rows.py': [
        ('      and {"f1", "t1"} <= {r[0] for r in get_conn().execute(f"SELECT paper_trade_id FROM {LR.book(get_conn())}")})\nLR.ensure(get_conn())\n',
         '      and {"f1", "t1"} <= {r[0] for r in get_conn().execute(f"SELECT paper_trade_id FROM {LR.book(get_conn())}")})\nLR.ensure(get_conn())                                 # ── LIVE_DAY1_20261229 ──\nbuy("t3", sid="ORB_V1", sym="NIFTY26DEC26100CE", lots=1, size=65, cls=None)\ncheck("TC-LTAB-0034", "a trade whose strategy names no leg has none in the panel and in the broker check, never its row id", [l["leg"] for l in CR._legs("ORB_V1", []) if l["id"] == "LIVE:t3"] == [None], CR._legs("ORB_V1", []))\nget_conn().execute("DROP VIEW trade_book")\nPR.close_paper_trade(paper_trade_id="t3", exit_price=125.0, exit_reason="EOD")\ncheck("TC-LTAB-0033", "a LIVE trade of trades is closed there also when the view is missing at that start", one("SELECT exit_price, exit_reason FROM trades WHERE trade_id=\'t3\'")[:] == (125.0, "EOD"))\nLR.ensure(get_conn())\n'),
    ],
    'backend/app/engine/bb_v3/beacon_engine.py': [
        ('WINDOW = (9 * 60 + 5, 15 * 60 + 31)\nLIVE_UNTIL = 15 * 60 + 44          # ── BB3_LIVE_20261229 ── a real order or position that is not over: looked after until then\n',
         "WINDOW = (9 * 60 + 5, 15 * 60 + 44)     # ── LIVE_DAY1_20261229 ── to 15:44 (was 15:31), as Sphinx's: options trade until 15:45, and an app started at 15:33 has to find\n                                        # its open trade first, sell it, and look at the account after the sale\nLIVE_UNTIL = WINDOW[1]\nDECIDE_UNTIL = 15 * 60 + 31         # later only what is open is looked after: no warm-up, no decisions\n"),
        ('        if not self._is_trading_day(d) or not WINDOW[0] <= hm <= (LIVE_UNTIL if self.gm.live_left() else WINDOW[1]):\n',
         '        if not self._is_trading_day(d) or not WINDOW[0] <= hm <= WINDOW[1]:\n'),
        ('        if self.ready:\n',
         '        if self.ready and hm <= DECIDE_UNTIL:\n'),
        ('        if m < 0 or now_i - self._last_exit_poll < EXIT_POLL_S:\n',
         "        if m < 0 or 0 <= now_i - self._last_exit_poll < EXIT_POLL_S:      # ── LIVE_DAY1_20261229 ── (0 <=: the computer's clock may be set back)\n"),
        ('                return                                     # ── BB3_LIVE_20261229 ── tried again in a minute; nothing is bought until they can be read\n        flat = self.gm.cfg() or {}\n',
         '                return                                     # ── BB3_LIVE_20261229 ── tried again in a minute; nothing is bought until they can be read\n        if hm > DECIDE_UNTIL:\n            return\n        flat = self.gm.cfg() or {}\n'),
    ],
    'backend/app/engine/bb_v3/beacon_manager.py': [
        ('    GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT = GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT\n\n',
         '    GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT = GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT\n    ALONE = True                       # ── LIVE_DAY1_20261229 ── Bobbin and Baobab buy BankNifty options too: a sale asks Zerodha how many units the\n                                       # account holds, and in a shared contract it could sell theirs, so a contract they hold is not bought\n\n'),
    ],
    'backend/app/engine/bb_v3/test_beacon_orders.py': [
        ('# backend/app/engine/bb_v3/test_beacon_orders.py — ── BB3_LIVE_20261229 ── (TD-409) TC-BB3-0129…0150\n',
         '# backend/app/engine/bb_v3/test_beacon_orders.py — ── BB3_LIVE_20261229 ── (TD-409) TC-BB3-0129…0150, 0159…0165\n'),
        ('\n    print(f"\\n{\'FAILED: \' + \', \'.join(T.FAILS) if T.FAILS else \'all passed\'}")\n',
         '\n    # ── LIVE_DAY1_20261229 ── what the review found\n    print("late in the day, the clock, a second row, another strategy")\n\n    def late_start(t, mode="LIVE", **kw):\n        wipe()\n        row("call", cs, d=d, t="14:00", mode=mode)\n        got = live(dict(L, trade_execution_mode="LIVE"), **kw)\n        got[2].old, got[3].held = {cs: (100.0, 5, 99.0)}, {cs: QTY} if mode == "LIVE" else {}\n        CLOCK.t = at(d, t)\n        return got\n    out = []\n    for t in ("15:30", "15:33", "15:40"):\n        mgr, eng, kite, ex = late_start(t)\n        ticks(eng, at(d, t, 45))\n        out.append((ex.left(), rows()[0]["exit_time"] is not None and rows()[0]["exit_time"] - at(d, t) < 45, len(ex.sent)))\n    check("TC-BB3-0159", "the app is started at 15:30, 15:33 or 15:40 with a real call open: it is taken up and sold within a minute (options trade until 15:45)", out == [({}, True, 1)] * 3, out)\n\n    mgr, eng, kite, ex = late_start("15:20")\n    ex.closed = True\n    ticks(eng, at(d, "15:33"))\n    held, ex.closed, real = ex.left(), False, ex.place_market_sell\n\n    def both(symbol, qty):                                 # the user sells it in Kite in the same moment\n        oid = real(symbol, qty)\n        ex.held[symbol] -= qty\n        return oid\n    ex.place_market_sell = both\n    ticks(eng, at(d, "15:40"))\n    check("TC-BB3-0160", "a sale that goes through only at 15:33, when the user has just sold the same units in Kite: the account is short, and it is said the same day", held == {cs: QTY} and ex.held[cs] == -QTY and "SNX_SHORT" in codes(), (held, ex.held, codes()))\n\n    wipe()\n    row("call", cs, d=d, t=hhmm(c["candle_ts"]))            # (a minute after its buy: no exit signal yet)\n    mgr, eng, kite, ex = live()\n    kite.old, ex.held = {cs: (100.0, 5, 99.0)}, {cs: QTY}\n    CLOCK.t = c["entry_time"] + 90\n    ticks(eng, CLOCK.t + 20)\n    assert ex.left() == {cs: QTY} and mgr.pos is not None, (ex.left(), rows())\n    CLOCK.t -= 300\n    kite.old = {cs: (60.0, 1, 59.0)}\n    t0 = CLOCK.t\n    ticks(eng, t0 + 4)\n    check("TC-BB3-0161", "the computer\'s clock is set back five minutes with a real trade open: its stop still acts within seconds", not ex.left() and rows()[0]["exit_reason"] == "SL", (ex.left(), rows()))\n\n    wipe()\n    row("put", pe, d=d, t="09:16", mode="PAPER", pid="pap")\n    row("call", cs, d=d, t=hhmm(c["candle_ts"]), pid="real")\n    mgr, eng, kite, ex = live()\n    kite.old, ex.held = {cs: (100.0, 5, 99.0), pe: (100.0, 5, 99.0)}, {cs: QTY}\n    CLOCK.t = c["entry_time"] + 90\n    ticks(eng, CLOCK.t + 5)\n    a = (mgr.pos and mgr.pos.symbol, {r["paper_trade_id"]: r["exit_reason"] for r in rows()}, ex.left())\n    kite.old[cs] = (60.0, 1, 59.0)\n    ticks(eng, CLOCK.t + 4)\n    check("TC-BB3-0162", "an older paper trade of the day that was never closed stands before the real one: the real one is watched, and sold at its stop",\n          a == (cs, {"pap": "STALE", "real": None}, {cs: QTY}) and not ex.left() and {r["paper_trade_id"]: r["exit_reason"] for r in rows()}["real"] == "SL", (a, rows()))\n\n    out = []\n    for other in ({cs: 60}, {}):\n        wipe()\n        mgr, eng, kite, ex = live()\n        kite.old = {cs: (100.0, 5, 99.0)}\n        CLOCK.t = at(d, "11:30")\n        BT.LEDGER.register("BB_V1", lambda other=other: other)\n        BT._REFUSED_SEEN.clear()\n        try:\n            r = mgr.open_trade(symbol=cs, token=TOK[cs], side=cs[-2:], leg="call", ltp=100.0, sig_ts=at(d, "11:29"), stop_frac=.15, lot=LOT)\n        finally:\n            BT.LEDGER.unregister("BB_V1")\n        out.append((bool(r), len(ex.sent), mgr.pos is not None))\n    check("TC-BB3-0163", "a contract that Bobbin holds on the same account is not bought (a sale could not tell the units apart); without him it is", out == [(False, 0, False), (True, 1, True)], out)\n\n    mgr, eng, kite, ex = late_start("14:10")\n    mgr.cfg_fn, was = (lambda: dict(L, trade_execution_mode="OFF")), mgr.cfg_fn\n    real, T.SM.get_conn = T.SM.get_conn, lambda: 1 / 0\n    try:\n        ticks(eng, CLOCK.t + 5)\n    finally:\n        T.SM.get_conn = real\n    check("TC-BB3-0164", "set to OFF, the app restarts and cannot read its trade book: the bell says it, because a real trade may be open", mgr.mode() == "OFF" and "RESUME_FAIL" in codes(), (mgr.mode(), codes()))\n\n    wipe()\n    mgr, eng, kite, ex = live()\n    asked = []\n    eng.feed.index_sessions = lambda day: (asked.append(day), {})[1]\n    CLOCK.t = at(d, "15:35")\n    ticks(eng, at(d, "15:46"))\n    check("TC-BB3-0165", "first started at 15:35 with nothing open: quiet, no price history is asked for, no order", ALERTS == [] and asked == [] and ex.sent == [] and rows() == [], (ALERTS[:3], len(asked)))\n\n    print(f"\\n{\'FAILED: \' + \', \'.join(T.FAILS) if T.FAILS else \'all passed\'}")\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_engine.py': [
        ('        if now_i - self._poll_at < every or (why is None and pos.carried) or m < 0:\n',
         "        if 0 <= now_i - self._poll_at < every or (why is None and pos.carried) or m < 0:      # ── LIVE_DAY1_20261229 ── (0 <=: the computer's clock may be set back)\n"),
    ],
    'backend/app/engine/snx_v1/sphinx_manager.py': [
        ('                                "SNX_NOT_THERE"})\n',
         '                                "SNX_NOT_THERE", "RESUME_FAIL"})        # ── LIVE_DAY1_20261229 ── (RESUME_FAIL: a real trade may be open that the app cannot read)\n'),
        ('    GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT = GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT\n\n',
         '    GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT = GROUP, LEG_WORDS, EXIT_WORDS, INDEX_LOT\n    ALONE = False                                          # ── LIVE_DAY1_20261229 ── a contract that another strategy holds is not bought (Beacon)\n\n'),
        ('        return self._rows(f"SELECT {self._COLS} FROM paper_trades WHERE strategy_name=? AND exit_price IS NULL"\n                          " AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY candle_ts", (self.SID,))\n\n',
         '        """Oldest first, ── LIVE_DAY1_20261229 ── a real one before any paper one: the first is taken up, a second one is not watched."""\n        rows = self._rows(f"SELECT {self._COLS} FROM paper_trades WHERE strategy_name=? AND exit_price IS NULL"\n                          " AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY candle_ts", (self.SID,))\n        return sorted(rows, key=lambda r: str(r.get("trade_mode") or "").upper() != "LIVE")\n\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_orders.py': [
        ('            og = BT.open_claim(symbol, self.SID, "BUY", int(qty))\n',
         '            others = BT.LEDGER.holders(symbol, self.SID) if self.ALONE else None      # ── LIVE_DAY1_20261229 ──\n            og = f"{\', \'.join(sorted(others))} holds it on the same account" if others else BT.open_claim(symbol, self.SID, "BUY", int(qty))\n'),
    ],
    'backend/app/trust/test_trust_bridge.py': [
        ('      and len([x for x in TS.day_rows(SRC) if x["strategy"] == "TMA_V2" and x["day"] == DAY]) == 1)\n\n',
         '      and len([x for x in TS.day_rows(SRC) if x["strategy"] == "TMA_V2" and x["day"] == DAY]) == 1)\n# ── LIVE_DAY1_20261229 ── "Run now" of the page: worked out again, not sent to the channel again\nr = TJ.run(now=NOW + 3700, replay=stub_replay, force=True)\ncheck("TC-TRUST-0128", "\\"Run now\\" on a copy whose report was sent works it out again and sends nothing", r["state"] == "ok" and len(sent) == 1, (r, sent))\nmeta_f = home / "meta.json"\nmeta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT + 60}))\nr = TJ.run(now=NOW + 3800, replay=stub_replay, force=True)\nr2 = TJ.run(now=NOW + 3900, replay=stub_replay)\ncheck("TC-TRUST-0128", "\\"Run now\\" before the evening run: that one sends the report, the evening run not once more", r["state"] == "ok" and r2["state"] == "current" and len(sent) == 2, (r, r2, len(sent)))\nmeta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT + 120}))\nTJ._notify = lambda text: (sent.append(text), False)[1]         # no such channel, or Telegram refuses\nr = TJ.run(now=NOW + 4000, replay=stub_replay)\nTJ._notify = lambda text: (sent.append(text), True)[1]\nr2 = TJ.run(now=NOW + 4100, replay=stub_replay, force=True)\nr3 = TJ.run(now=NOW + 4200, replay=stub_replay, force=True)\ncheck("TC-TRUST-0128", "the channel did not get the evening\'s report: \\"Run now\\" sends it, once", len(sent) == 4 and r2["state"] == r3["state"] == "ok", (r, r2, r3, len(sent)))\nTJ._notify = lambda text: sent.append(text)\nmeta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT}))\ndel sent[1:]\n\n'),
    ],
    'backend/app/trust/trust_job.py': [
        ('\nimport time\n',
         '\nimport json\nimport time\n'),
        ('def _notify(text: str) -> None:\n',
         'def _sent(sid: str, value: Optional[int] = None) -> Optional[int]:\n    """── LIVE_DAY1_20261229 ── The copy (its time) whose report the channel got last; 0 = the last one did not get there; None = not known. value: remember it."""\n    p = _trust_dir() / "sent.json"\n    try:\n        d = json.loads(p.read_text())\n    except Exception:\n        d = {}\n    if value is not None:\n        try:\n            p.parent.mkdir(parents=True, exist_ok=True)\n            p.write_text(json.dumps({**d, sid: value}))\n        except Exception as e:\n            _audit(f"sent.json not written: {type(e).__name__}")\n        return value\n    return d.get(sid)\n\n\ndef _notify(text: str) -> bool:\n'),
        ('        notify_channel_report(text, str(_settings().get("telegram_channel") or "Market Makers"))\n',
         '        return bool(notify_channel_report(text, str(_settings().get("telegram_channel") or "Market Makers")))\n'),
        ('        _audit(f"report not sent: {type(e).__name__}")\n\n',
         '        _audit(f"report not sent: {type(e).__name__}")\n        return False\n\n'),
        ('        if notify and st.get("telegram", True):\n            _notify(text)\n',
         '        # ── LIVE_DAY1_20261229 ── the channel gets the report of a copy once: "Run now" works it out again, and sends only what did not get there\n        had = _sent(sid)\n        if had is None and last:\n            had = last.get("mirror_at")\n        if notify and st.get("telegram", True) and (mirror_at is None or had != mirror_at):\n            _sent(sid, 0 if _notify(text) is False else int(mirror_at or 0))\n'),
    ],
    'frontend/src/pages/Settings.jsx': [
        ("                <Note>Backtest on the app's own runner, October 2021 to December 2026 at 10 lots: ₹78.4 lakh after ₹2 slippage a leg and charges. The study: about ₹15 lakh a year, the worst fall ₹1.74 lakh, 6 losing months of 61.</Note>\n",
         "                <Note>Backtest on the app's own runner, October 2021 to December 2026 at 10 lots: ₹75.7 lakh after ₹2 slippage a leg and charges: about ₹14.5 lakh a year, the worst fall ₹1.74 lakh, 7 losing months of 61.</Note>\n"),
    ],
}
NEW = {
    'backend/app/engine/bb_v3/test_beacon_orders_router.py':
        '#!/usr/bin/env python3\n# backend/app/engine/bb_v3/test_beacon_orders_router.py — ── LIVE_DAY1_20261229 ── (TD-409) TC-BB3-0154…0158\n#\n# Beacon\'s real orders through the app\'s own code, end to end: BeaconEngine -> BeaconManager -> StrategyExecutor -> ExecutionRouter ->\n# ZerodhaOrderExecutor -> relay (its HTTP is a stand-in) -> a stand-in for Zerodha with a list of orders. What goes out for a BankNifty\n# option (exchange, product, size, limit, tag), a lost answer, a refusal, a sale in part. The many ways an order can go wrong are\n# Sphinx\'s suite (snx_v1/test_sphinx_orders_chain.py: the same order code). Throw-away HOME, no network, no broker.\n#\n#   python3 backend/app/engine/bb_v3/test_beacon_orders_router.py\nimport json\nimport shutil\nimport sys\nimport types\nfrom datetime import datetime, timedelta\nfrom pathlib import Path\n\nsys.path.insert(0, str(Path(__file__).resolve().parents[3]))\n\nimport app.engine.bb_v3.test_beacon_engine as T                                  # noqa: E402  (its market, clock, paper book, throw-away HOME)\nfrom app.engine.bb_v3.test_beacon_engine import ALERTS, CLOCK, DAYS, FLAT, MG, SYM, TOK, FakeKite, at, build, check, rows  # noqa: E402\nimport app.execution.strategy_executor as SE                                     # noqa: E402\nimport app.execution.zerodha_executor as ZE                                      # noqa: E402\nfrom app.execution import broker_truth as BT, instance_guard as IG, order_notes as ON      # noqa: E402\nfrom app.execution.execution_router import ExecutionRouter                       # noqa: E402\nfrom app.marketdata.ltp_store import LTPStore                                    # noqa: E402\n\nIG.start_poll = lambda *a, **k: None                                             # the app\'s watch over late orders has its own thread: not on this clock\nBT.DB_FALLBACK = False\nD = DAYS[16]\nCE = next(s for (e, K, side), s in SYM.items() if side == "CE" and e == T.BY_DATE[D]["expiry"])\nNOTES = [MG.BeaconManager._note_file(w) for w in ("buy", "sale", "kill")]\nCUR = {}\nnaive = lambda t: datetime(1970, 1, 1) + timedelta(seconds=int(t) + 19800)       # noqa: E731\n\n\nclass Zerodha:\n    VARIETY_REGULAR, ORDER_TYPE_LIMIT, PRODUCT_NRML, TRANSACTION_TYPE_BUY, TRANSACTION_TYPE_SELL = "regular", "LIMIT", "NRML", "BUY", "SELL"\n    api_key, access_token = "k", "t"\n\n    def __init__(self):\n        self.book, self.last, self.best = [], 100.0, 101.0\n\n    def new(self, kw, n=None):\n        n = kw["quantity"] if n is None else n\n        o = dict(order_id=f"26122900{len(self.book) + 1:03d}", tradingsymbol=kw["tradingsymbol"], transaction_type=kw["transaction_type"], quantity=kw["quantity"], price=kw["price"],\n                 tag=kw.get("tag"), status="COMPLETE" if n == kw["quantity"] else "OPEN", filled_quantity=n, pending_quantity=kw["quantity"] - n,\n                 average_price=(self.best if kw["transaction_type"] == "BUY" else self.last - 1) if n else 0.0, status_message="", order_timestamp=naive(CLOCK.t))\n        self.book.append(o)\n        return Answer(200, {"order_id": o["order_id"]})\n\n    def orders(self):\n        return [dict(o) for o in self.book]\n\n    def held(self):\n        return sum(o["filled_quantity"] * (1 if o["transaction_type"] == "BUY" else -1) for o in self.book)\n\n    def positions(self):\n        return {"net": [{"tradingsymbol": CE, "exchange": "NFO", "product": "NRML", "quantity": self.held(), "average_price": 100.0, "day_buy_quantity": 0, "day_sell_quantity": 0}] if self.book else [], "day": []}\n\n    def quote(self, k):\n        CUR["asked"].append(k)\n        return {k: {"last_price": self.last, "depth": {"buy": [{"price": self.last - 1}], "sell": [{"price": self.best}]}}}\n\n    def ltp(self, k):\n        return {k: {"last_price": self.last}}\n\n\nclass Answer:\n    def __init__(self, code, body):\n        self.status_code, self._b, self.ok, self.text = code, body, code < 400, json.dumps(body)\n\n    def json(self):\n        return self._b\n\n\ndef relay(url, json=None, headers=None, timeout=None):\n    K = CUR["z"]\n    if url.endswith("/relay/cancel_order"):\n        for o in K.book:\n            if o["order_id"] == json["order_id"] and o["status"] == "OPEN":\n                o["status"] = "CANCELLED"\n        return Answer(200, {"ok": True})\n    kw = {k: v for k, v in json.items() if k not in ("api_key", "access_token")}\n    CUR["sent"].append(kw)\n    how = CUR["how"].pop(0) if CUR["how"] else "fill"\n    if how == "refuse":\n        return Answer(400, {"error": "Insufficient funds", "kite_exception": "InputException", "code": 400})\n    got = K.new(kw, {"fill": None, "third": kw["quantity"] // 3, "lost": None}[how])\n    if how == "lost":\n        raise ZE.requests.exceptions.ReadTimeout("read timed out")\n    return got\n\n\ndef app(*how, lots=3, best=101.0):\n    for f in NOTES:\n        f.unlink(missing_ok=True)\n    BT.reset_app_orders()\n    ON._reset_for_tests()\n    T.wipe()\n    K = Zerodha()\n    K.best = best\n    CUR.update(z=K, sent=[], how=list(how), asked=[])\n    ZE._load_relay_config = lambda: {"relays": [{"url": "http://relay-1", "host": "relay-1", "secret": "s", "is_primary": True}]}\n    ze = ZE.ZerodhaOrderExecutor(types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None, get_trade_kite=lambda: K, get_data_kite=lambda: K))\n    ze._ensure_trading_enabled, ze._get_lot_size, ze.EXIT_TICK_FRESH_S = lambda: None, lambda kite, symbol, qty: 30, 1e18\n    ex = SE.StrategyExecutor("BB_V3", build=lambda b: ExecutionRouter(ze), resolve=lambda: "ZERODHA", is_open=lambda: 0, pin_path=T.TMP / "pin.json")\n    fk = FakeKite(CLOCK)\n    fk.old = {CE: (100.0, 5, 99.0)}\n    m, e, _ = build(dict(FLAT, trade_execution_mode="LIVE", lots=lots, call_on=False, put_on=False, weekend_on=False), kite=fk)\n    m.attach_executor(ex)\n    m.sleep = lambda s: setattr(CLOCK, "t", CLOCK.t + s)\n    SE._is_live = lambda sid: True\n    CLOCK.t = at(D, "11:28")\n    for _ in range(90):\n        e.tick(CLOCK.t)\n        CLOCK.t += 1\n    LTPStore.update(CE, 100.0)\n    sig = (int(CLOCK.t) // 60 - 1) * 60\n    px = m.open_trade(symbol=CE, token=TOK[CE], side="CE", leg="call", ltp=100.0, sig_ts=sig, stop_frac=.15, lot=30)\n    return K, m, e, px\n\n\ndef main():\n    ZE.requests.post = relay\n    print("BB_V3 Beacon: a real order from the engine down to Zerodha")\n    K, m, e, px = app()\n    s = CUR["sent"][0]\n    check("TC-BB3-0154", "the buy that goes out: a limit order on NFO, NRML, 3 lots = 90 units, 1% over the best offer on a price step of 5 paise, with a tag of its own; the best offer was asked for that contract",\n          px == 101.0 and (s["exchange"], s["product"], s["transaction_type"], s["quantity"], s["order_type"], s["tradingsymbol"]) == ("NFO", "NRML", "BUY", 90, "LIMIT", CE) and 102.0 <= s["price"] <= 102.05 and\n          abs(s["price"] * 20 - round(s["price"] * 20)) < 1e-6 and s.get("tag") and CUR["asked"] == [f"NFO:{CE}"] and m.pos.qty == 90 and abs(m.pos.sl - 101 * .85) < 1e-6 and K.held() == 90, (px, s, CUR["asked"], m.pos))\n    m.close_trade(reason="SL")\n    check("TC-BB3-0155", "its sale: one order of the same size on NFO; the account ends empty, the row has the real price", len(CUR["sent"]) == 2 and (CUR["sent"][1]["exchange"], CUR["sent"][1]["transaction_type"], CUR["sent"][1]["quantity"]) == ("NFO", "SELL", 90)\n          and K.held() == 0 and m.pos is None and rows()[0]["exit_price"] == 99.0, (CUR["sent"], rows()))\n    K, m, e, px = app(best=130.0)\n    check("TC-BB3-0156", "a best offer far over the last trade is not paid: the limit stays 3% over the last trade", CUR["sent"][0]["price"] == 103.0, CUR["sent"][0])\n    K, m, e, px = app("lost")\n    for _ in range(60):\n        e.tick(CLOCK.t)\n        CLOCK.t += 1\n    check("TC-BB3-0157", "the answer to the buy is lost: it is found by its tag, bought once, and is the trade with its stop", len(CUR["sent"]) == 1 and K.held() == 90 and m.pos is not None and m.pos.qty == 90 and m.late is None, (CUR["sent"], m.pos, m.late, ALERTS))\n    K, m, e, px = app("refuse")\n    check("TC-BB3-0158", "Zerodha refuses the buy: no trade, no second order, and it is said with Zerodha\'s words", px is None and m.pos is None and m.late is None and len(CUR["sent"]) == 1 and K.held() == 0 and rows() == [] and any("Insufficient funds" in str(a) for a in ALERTS), (px, CUR["sent"], ALERTS))\n\n    print(f"\\n{\'FAILED: \' + \', \'.join(T.FAILS) if T.FAILS else \'all passed\'}")\n    return 1 if T.FAILS else 0\n\n\nif __name__ == "__main__":\n    try:\n        rc = main()\n    finally:\n        shutil.rmtree(T.TMP, ignore_errors=True)\n    sys.exit(rc)\n',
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
    if not all(os.path.isdir(os.path.join(repo, "frontend", "node_modules", m)) for m in ("esbuild", "jsdom")):
        print("  not run here (the web packages are not installed): " + ", ".join(NEED_NPM))
        TESTS = [t for t in TESTS if t not in NEED_NPM]
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied: the review's fixes for the first day with real orders. Commit the changed files and this script.")
