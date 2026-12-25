"""
test_ui_compare.py — UI_SAY_IT_20261225 (TD-356, DEF-280): Compare Runs puts the ticked runs side by side again. The view was
always there; its button was lost in v9.3.9. Real browser, BUILT frontend, the REAL /api/backtest routes on a throw-away database
with made-up runs. Like test_ui_fib.py it serves the page on a port of its own, so it may run while Scalp is open.
UI_ONE_LOOK_20261225 (TD-360, finding 27): the list says in one line what sets a run apart, amounts never break, and the report shows
only what differs (TC-UIBT-0034…0045; the rules themselves: scripts/test_run_diff.mjs, app/backtest/report/test_report_engine.py).

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_compare.py [--shots FOLDER]   [CHROME=/path/to/chrome]
"""
import os
import re
import socket
import sys
from datetime import date
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
from app.api.backtest_routes import router as backtest                 # noqa: E402
from app.backtest.fib.fixture_market import market, sessions           # noqa: E402
from app.backtest.repo import backtest_repo as R                       # noqa: E402
from app.utils.app_paths import APP_HOME                               # noqa: E402

assert str(APP_HOME).startswith(U.TMP), APP_HOME
(APP_HOME / "backtest").mkdir(parents=True, exist_ok=True)
DB = str(APP_HOME / "backtest" / "backtest.db")
market(DB, sessions(date(2026, 11, 2), 2), 5).close()
U.RC.runs_db_path = lambda: DB
_quiet = list(U.app.router.routes)
U.app.include_router(backtest)
U.app.router.routes[:] = [r for r in U.app.router.routes if r not in _quiet] + _quiet
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else ""
MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = os.environ.get("CHROME") or (MAC if os.path.exists(MAC) else "/usr/bin/google-chrome")
fails, N = [], [0]
DAY0 = 1793596680                                                      # 2 Nov 2026, 09:18 IST


def check(tc, ok, msg, detail=""):
    N[0] += 1
    print(("  ✓ " if ok else "  ✗ ") + f"{tc}  {msg}" + ("" if ok else f"\n        -> {str(detail)[:500]}"), flush=True)
    if not ok:
        fails.append(tc)


def run(n, sid, lots, nets, status="done", **more):
    trades = [SimpleNamespace(symbol="NIFTY26N1025500CE", instrument_type="CE", strike=25500.0, expiry="2026-11-10", direction="SHORT", entry_ts=DAY0 + i * 86400, entry_price=100.0, sl=140.0,
                              tp=None, exit_ts=DAY0 + i * 86400 + 9000, exit_price=90.0, exit_reason="EOD" if v > 0 else "SL", pnl=v + 50.0, qty=lots * 65, ambiguous_fill=False, max_adverse=-500.0,
                              max_favorable=900.0, charges=50.0, net_pnl=float(v), condition=None, synthetic=False, synth_kind=None) for i, v in enumerate(nets)]
    won = sum(v > 0 for v in nets)
    summary = {"total_trades": len(nets), "wins": won, "losses": len(nets) - won, "win_rate": round(100 * won / len(nets), 2), "gross_pnl": sum(nets) + 50 * len(nets),
               "total_charges": 50 * len(nets), "net_pnl": sum(nets)}
    cfg = {"lots": lots, "lot_size": 65, "quantity": lots * 65, "sl_pct": 40, "slippage_pts": 0.25, **more}
    rid = f"0000000{n}-0000-4000-8000-000000000000"
    R.persist_run({"run_id": rid, "summary": summary, "config": cfg, "trades": trades,
                   "meta": {"strategy_id": sid, "underlying": "NIFTY", "date_from": "2026-11-02", "date_to": "2026-11-06", "created_at": DAY0 + n * 3600, "config": cfg, "status": status}})
    return rid


RUNS = [run(1, "IC_V2", 10, [2100, -900, 1500]), run(2, "TMA_V2", 5, [4000, -1200]), run(3, "VET_V1", 3, [700, 300, -250, 90])]
U.start(PORT)
from playwright.sync_api import sync_playwright                        # noqa: E402

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
    for width in (1440, 1100):
        ctx = b.new_context(viewport={"width": width, "height": 900}, timezone_id="Asia/Kolkata")
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level="admin")))
        pg.route("**/api/app/settings", lambda r: r.fulfill(json={"settings": {"pages": {"backtest": True}}, "pages": {"backtest": True}}))
        pg.goto(f"http://preview.test:{PORT}/#/backtest")
        pg.get_by_role("button", name="Compare Runs", exact=True).click(timeout=60000)
        ticks, go = pg.locator("tbody input[type=checkbox]"), pg.locator("[data-testid=side-by-side]")
        ticks.nth(2).wait_for()
        body = lambda: re.sub(r"\s+", " ", pg.inner_text("body").replace("\xa0", " "))      # noqa: E731
        seen = [(go.inner_text(), go.is_disabled())]
        for i in (0, 1):
            ticks.nth(i).click()
            seen.append((go.inner_text(), go.is_disabled()))
        check("TC-UIBT-0001", seen == [("Compare side by side", True), ("Compare side by side (1)", True), ("Compare side by side (2)", False)],
              f"{width}: the button waits for two ticked runs and counts them", seen)
        if width == 1440:
            pg.route(f"**/api/backtest/runs/{RUNS[0]}", lambda r: r.fulfill(status=500, json={"detail": "x"}))
            ticks.nth(2).click()
        go.click()
        pg.get_by_text("Equity curves (overlay)").wait_for()
        pg.wait_for_function("() => !document.body.innerText.includes('Loading run trades')")
        t = body()
        heads = pg.locator("table thead th").all_inner_texts()
        if SHOTS:
            os.makedirs(SHOTS, exist_ok=True)
            pg.screenshot(path=f"{SHOTS}/compare-{width}.png")
        check("TC-UIBT-0002", len(heads) == (4 if width == 1440 else 3) and "● baseline" in heads[1] and re.search(r"Settings: every strategy has its own", t, re.I) and re.search(r"Net P&L .*840.*2,800", t),
              f"{width}: one column per run, first the settings, then the figures", (heads, t[-900:]))
        check("TC-UIBT-0003", pg.locator("svg path, svg polyline").count() >= 2 and pg.get_by_role("button", name="Delete selected").count() == 0,
              f"{width}: the curves lie over each other; nothing can be deleted from here")
        over = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        pg.locator("[data-testid=all-runs]").click()
        kept = [ticks.nth(i).is_checked() for i in range(3)]
        check("TC-UIBT-0004", kept == [True, True, width == 1440] and "Compare side by side (" in go.inner_text(), f"{width}: back to all runs, the ticks are still there", kept)
        check("TC-UIBT-0005", errors == [] and over <= 0, f"{width}: no script error{', also with a run that cannot be read' if width == 1440 else ''}; not wider than the window", (errors, over))
        ctx.close()

    # ── UI_ONE_LOOK_20261225 ── five runs of one strategy more, with large amounts
    V = {"trend_len": 40, "range_len": 0.618, "ema_fast1": 10, "ema_fast2": 20, "timeframe_minutes": 5, "leg_action": "SELL", "hedge_enabled": True, "hedge_max_premium": 4, "direction": "BOTH",
         "strike_selection": "atm", "atm_offset": 0, "exit_time": "15:15", "tp_pct": 0, "max_trades_per_day": 2, "rollover_enabled": True, "roll_time": "15:00"}
    BIG = [run(10 + i, "VET_V1", 10, nets, **dict(V, sl_pct=sl, max_trades_per_day=cap)) for i, (sl, cap, nets) in enumerate((
        (30, 2, [1188120, -21400]), (40, 2, [-988120, 512000]), (50, 3, [733000, -12000]), (50, 3, [733000, -13000])))]
    line = lambda pg, rid: re.sub(r"\s+", " ", pg.locator("[data-testid=run-settings] button").nth([r for r in pg.evaluate("() => [...document.querySelectorAll('[data-run]')].map((e) => e.dataset.run)")].index(rid)).inner_text())  # noqa: E731
    for width in (1440, 1100):
        ctx = b.new_context(viewport={"width": width, "height": 900}, timezone_id="Asia/Kolkata")
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level="admin")))
        pg.route("**/api/app/settings", lambda r: r.fulfill(json={"settings": {"pages": {"backtest": True}}, "pages": {"backtest": True}}))
        pg.goto(f"http://preview.test:{PORT}/#/backtest")
        pg.get_by_role("button", name="Compare Runs", exact=True).click(timeout=60000)
        pg.locator("[data-testid=run-settings]").nth(6).wait_for()
        pg.get_by_role("button", name="VET", exact=True).click()                       # the run of the first part is a VET run too: only the four with the same shape
        pg.get_by_placeholder("settings, e.g. sl % 30 & lots 10").fill("trend len 40")
        pg.wait_for_function("() => document.querySelectorAll('[data-testid=run-settings]').length === 4")
        said = {rid: line(pg, rid) for rid in BIG}
        tall = pg.evaluate("() => Math.max(...[...document.querySelectorAll('[data-testid=run-settings] button')].map((e) => e.getBoundingClientRect().height))")
        check("TC-UIBT-0034", [said[r] for r in BIG] == ["▸ SL % 30 · Max trades per day 2", "▸ SL % 40 · Max trades per day 2"] + 2 * ["▸ SL % 50 · Max trades per day 3"], f"{width}: one line per run, only what differs from the other runs of its strategy", said)
        if SHOTS:
            pg.locator("[data-testid=runs-table]").scroll_into_view_if_needed()
            pg.screenshot(path=f"{SHOTS}/list-{width}.png")
        check("TC-UIBT-0035", tall < 26, f"{width}: the settings of a run stand on one line", tall)
        broken = pg.evaluate("""() => [...document.querySelectorAll('[data-testid=runs-table] tbody tr:not([data-testid]) td')].filter((td) => /₹/.test(td.innerText)).filter((td) => {
            for (const n of td.querySelectorAll('*').length ? [td, ...td.querySelectorAll('*')] : [td]) for (const t of n.childNodes) if (t.nodeType === 3 && t.data.trim()) { const r = document.createRange(); r.selectNodeContents(t); if (r.getClientRects().length > 1) return true; }
            return false; }).map((td) => td.innerText)""")
        check("TC-UIBT-0036", broken == [] and "−₹4,76,120" in pg.inner_text("[data-testid=runs-table]"), f"{width}: no amount is broken, and a loss has its minus before the ₹", broken)
        room = pg.evaluate("() => { const t = document.querySelector('[data-testid=runs-table]'); return t.offsetWidth - t.parentElement.clientWidth; }")
        check("TC-UIBT-0037", room <= (0 if width == 1440 else 60), f"{width}: the list fits ({room} px over)", room)
        ctx.close() if width == 1100 else None
        if width == 1100:
            check("TC-UIBT-0005", errors == [], "1100: no script error in the list", errors)
            continue
        pg.locator("[data-testid=run-settings] button").first.click()
        one = pg.locator("[data-testid=run-settings] button").first.inner_text()
        pg.locator("[data-testid=settings-all]").click()
        alls = pg.locator("[data-testid=run-settings] button").all_inner_texts()
        pg.locator("[data-testid=settings-all]").click()
        shut = pg.locator("[data-testid=run-settings] button").all_inner_texts()
        check("TC-UIBT-0038", all(w in one for w in ("Signal EMA10/20", "Max trades/day 3", "Hedge wing", "Rollover @15:00")) and "undefined" not in one and all(a.startswith("▾") for a in alls) and all(a.startswith("▸") for a in shut),
              "a press shows all settings of that run; the button above does it for every run, and back", (one, alls[:2], shut[:2]))
        box = pg.get_by_placeholder("settings, e.g. sl % 30 & lots 10")
        found = []
        for words in ("SL % 40", "trades/day 3 & sl50%", "trend len 40 & max trades per day 2", "nothing like this", "sl % 40 & lots 10"):
            box.fill(words)
            pg.wait_for_timeout(250)
            found.append(pg.locator("[data-testid=run-settings]").count())
        box.fill("")
        check("TC-UIBT-0039", found == [2, 2, 2, 0, 1], "the settings filter finds the words the list shows and the short form it had before", found)
        ticks = pg.locator("[data-testid=runs-table] tbody input[type=checkbox]")
        for rid in BIG[:3]:
            pg.locator(f"[data-run='{rid}'] input[type=checkbox]").click()
        pg.get_by_role("button", name="Report (3)").click()
        rep = pg.locator("[data-testid=report-view]")
        rep.wait_for()
        t = re.sub(r"\s+", " ", rep.inner_text())
        size = rep.evaluate("(e) => [e.scrollHeight, e.querySelectorAll('table').length]")
        if SHOTS:
            pg.screenshot(path=f"{SHOTS}/report.png")
        check("TC-UIBT-0040", "SL %" in t and "Max trades per day" in t and "sl_pct" not in t and "2 settings differ." in t and size[1] <= 7 and size[0] < 2400, f"the report shows the two settings that differ, in words ({size[0]} px, {size[1]} tables)", (size, t[:900]))
        pg.get_by_role("button", name="Close", exact=True).click()
        pg.locator("[data-testid=side-by-side]").click()
        pg.get_by_text("Equity curves (overlay)").wait_for()
        t = body()
        few, more = re.search(r"SETTINGS THAT DIFFER: (\d+)", t, re.I), pg.locator("[data-testid=params-all]")
        rows = pg.locator("table tbody tr").count()
        apart = [r.split("\t")[0] for r in pg.locator("table tbody tr").all_inner_texts()[1:3]]
        more.click()
        rows2 = pg.locator("table tbody tr").count()
        check("TC-UIBT-0041", few and few[1] == "2" and rows2 - rows > 8 and all(a in pg.inner_text("table") for a in ["Rollover", *apart]), "side by side: first only the two settings that differ, all of them on demand, those two among them", (few and few[0], rows, rows2, apart, pg.inner_text("table")[:900]))
        if SHOTS:
            pg.screenshot(path=f"{SHOTS}/side.png")
        pg.locator("[data-testid=all-runs]").click()
        pg.locator(f"[data-run='{BIG[1]}']").get_by_text("Open", exact=True).click()
        pg.get_by_text("RUN PARAMETERS ·").first.wait_for()
        old = re.findall(r"[^\n]*(?:undefined|NaN)[^\n]*", pg.inner_text("body"))
        check("TC-UIBT-0045", old == [], "a run saved before a setting existed: the setting is left out, not called undefined", old)
        tiles = {}
        for unit in ("Daily", "Weekly", "Monthly"):
            pg.get_by_role("button", name=unit, exact=True).last.click()
            pg.wait_for_timeout(300)
            tiles[unit] = pg.locator("[data-testid=period-tile]").evaluate_all("(l) => l.map((e) => [e.innerText.replace(/\\s+/g, ' ').trim(), e.scrollWidth - e.clientWidth, e.lastElementChild.firstElementChild.getBoundingClientRect().width])")
        if SHOTS:
            pg.screenshot(path=f"{SHOTS}/tiles.png")
        d = tiles["Daily"]
        check("TC-UIBT-0044", len(d) == 2 and "−₹9,88,120" in d[0][0] and "+₹5,12,000" in d[1][0] and "1 trade, 0% won" in d[0][0] and "1 trade, 100% won" in d[1][0] and d[0][2] > d[1][2] > 0
              and "−₹4,76,120" in tiles["Monthly"][0][0] and "2 trades, 50% won" in tiles["Monthly"][0][0] and all(t[1] <= 0 for u in tiles.values() for t in u),
              "the period tiles: the amount as on every other page, the trades in words, the bar as long as the amount is large", tiles)
        check("TC-UIBT-0005", errors == [], "1440: no script error in the list, the report and the side-by-side view", errors)
        ctx.close()

    # ── UI_ONE_LOOK_20261225 ── the strategy buttons stood in one row and made the page 291 px too wide in the size the app opens in
    for width in (1440, 1100):
        ctx = b.new_context(viewport={"width": width, "height": 720}, timezone_id="Asia/Kolkata")
        pg = ctx.new_page()
        pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level="admin", strategies=["*"])))
        pg.route("**/api/app/settings", lambda r: r.fulfill(json={"settings": {"pages": {"backtest": True}}, "pages": {"backtest": True}}))
        pg.goto(f"http://preview.test:{PORT}/#/backtest")
        pg.get_by_role("button", name="Compare Runs", exact=True).wait_for(timeout=60000)
        over = {}
        for view in ("Run", "Queue", "Backfill", "Compare Runs", "Portfolio", "Parity"):
            pg.get_by_role("button", name=view, exact=True).first.click()
            pg.wait_for_timeout(700)
            over[view] = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            if view == "Run":
                rows = pg.locator("[data-testid=bt-strategies] button").evaluate_all("(l) => [l.length, l.filter((e) => e.scrollWidth > e.clientWidth || e.getBoundingClientRect().right > innerWidth).length]")
        check("TC-UIBT-0043", set(over.values()) == {0} and rows[0] >= 15 and rows[1] == 0, f"{width}: every view of the page fits the window, and every strategy button is whole", (over, rows))
        ctx.close()
    b.close()
print(f"\n{N[0] - len(fails)} of {N[0]} checks passed" + (f"; FAILED: {sorted(set(fails))}" if fails else ""))
sys.exit(1 if fails else 0)
