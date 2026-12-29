"""
test_ui_bb3.py — BB3_BACKTEST_20261226: BB_V3 "Beacon" on the Backtest page. Real browser, BUILT frontend, the REAL
/api/backtest routes and runner on a made-up BankNifty download (backend/app/backtest/bb3/fixture_bnf.py). Like
test_ui_fib.py it may run while Scalp is open: the page is served on a port of its own, and the browser is told to send
:47321 there and every other host nowhere.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_bb3.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import re
import socket
import sqlite3
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
from app.api.backtest_routes import router as backtest                 # noqa: E402
from app.backtest.bb3.fixture_bnf import market                        # noqa: E402
from app.utils.app_paths import APP_HOME                               # noqa: E402

assert str(APP_HOME).startswith(U.TMP), APP_HOME
(APP_HOME / "backtest" / "corpus").mkdir(parents=True, exist_ok=True)
TRUTH, DAYS = market(str(APP_HOME / "backtest" / "corpus" / "BANKNIFTY.db"))
sqlite3.connect(str(APP_HOME / "backtest" / "backtest.db")).close()
U.RC.runs_db_path = lambda: str(APP_HOME / "backtest" / "backtest.db")
_quiet = list(U.app.router.routes)
U.app.include_router(backtest)
U.app.router.routes[:] = [r for r in U.app.router.routes if r not in _quiet] + _quiet

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
SHOTS = os.environ.get("SHOTS") or (sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else "")
CHROME = os.environ.get("CHROME") or next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",) if os.path.exists(c)), None)
fails, N = [], [0]


def check(tc, ok, name, note=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  — {str(note)[:400]}" if note and not ok else ""))
    if not ok:
        fails.append(tc)


def api(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=20) as r:
        return json.loads(r.read())


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, f"{name}.png"), full_page=True)


OVER = """() => [...document.querySelectorAll('[data-bb3-form] *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1)
  .map(e => e.tagName + ' ' + e.textContent.slice(0, 40))"""
form = lambda pg: pg.locator("[data-bb3-form]")                        # noqa: E731
said = lambda pg: pg.locator("[data-bb3-sentence]").inner_text()      # noqa: E731


def field(pg, section, label):
    """The input under a label, inside one section of the form (Calls and Puts share their labels)."""
    return form(pg).locator(f"xpath=.//div[normalize-space(text())='{section}']/following-sibling::div[1]"
                            f"//span[normalize-space(text())='{label}']/following::*[self::input or self::select][1]")


def open_page(b, w, h, theme, level="admin", stored=None):
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata")
    pg = ctx.new_page()
    pg.set_default_timeout(8000)
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}');")
    if stored:                                                         # ── LIVE_FILL_20261229 ── what this browser kept from before
        pg.add_init_script(f"localStorage.setItem({json.dumps(stored[0])}, {json.dumps(json.dumps(stored[1]))});")
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level=level)))
    pg.route("**/api/app/settings", lambda r: r.fulfill(json={"theme": theme, "settings": {"pages": {"backtest": True}}, "pages": {"backtest": True}}))
    pg.goto("http://preview.test:47321/#/backtest")
    if level == "admin":
        pg.get_by_role("button", name=re.compile("^BB V3")).click(timeout=15000)
        form(pg).wait_for(timeout=10000)
    return pg


def run_now(pg):
    for i, d in ((0, DAYS[2]), (1, DAYS[-1])):
        pg.locator("input[type=date]").nth(i).fill(str(d))
    n0 = len(api("/api/backtest/runs")["runs"])
    pg.get_by_role("button", name=re.compile("Run backtest", re.I)).first.click()
    pg.locator("[data-bb3-by-leg]").wait_for(timeout=60000)
    end = time.time() + 20
    while time.time() < end and len(api("/api/backtest/runs")["runs"]) == n0:
        time.sleep(.3)
    pg.wait_for_timeout(500)
    run = api("/api/backtest/runs")["runs"][0]
    got = api(f"/api/backtest/runs/{run['run_id']}")
    meta = got.get("run") or got
    cfg = meta["config"] if not isinstance(meta.get("config"), str) else json.loads(meta["config"])
    return run, got["trades"], cfg


def table(pg, sel):
    return [[c.strip() for c in r.split("\t")] for r in pg.locator(sel).inner_text().splitlines()]


num = lambda s: float(s.replace("₹", "").replace(",", "").replace("−", "-").replace("+", "").replace("%", ""))   # noqa: E731
LEG = {"Call": "Calls", "Put": "Puts", "Weekend call": "Weekend calls"}


def main():
    from playwright.sync_api import sync_playwright
    U.start(PORT)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
            f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        pg = open_page(b, 1440, 1000, "dark")
        print("The form")
        s0 = said(pg)
        chip = lambda: form(pg).get_by_role("button", name=re.compile("study's L"))   # noqa: E731
        check("TC-BB3-0050", chip().inner_text() == "The study's L" and "Bollinger band (20, 1.5)" in s0 and "RSI above 70" in s0 and "RSI under 25" in s0
              and "10:00 up to 11:15 are watched" in s0 and "Weekend call bought at 15:21, sold 09:20" in s0 and "One trade at a time" in s0,
              "the page opens on the study's L and says it in words", s0)
        shot(pg, "bb3-form")
        field(pg, "Calls", "RSI above").fill("72")
        one, label = said(pg), chip().inner_text()
        chip().click()
        check("TC-BB3-0051", "RSI above 72" in one and label == "Back to the study's L" and "RSI above 70" in said(pg) and chip().inner_text() == "The study's L",
              "a change shows in the words and on the button; the button brings L back", (one, label))
        before = form(pg).locator("input, select").count()
        field(pg, "Puts", "Puts").select_option(label="Off")
        fewer = form(pg).locator("input, select").count()
        check("TC-BB3-0052", fewer < before and "Puts off." in said(pg), "puts off hide the put fields and the words say so", (before, fewer, said(pg)))
        field(pg, "Puts", "Puts").select_option(label="On")
        check("TC-BB3-0052", form(pg).locator("input, select").count() == before, "and puts on show them again")
        check("TC-BB3-0052", pg.get_by_text("Lot compounding", exact=False).first.is_visible() is False, "Beacon trades fixed lots: no lot compounding box")

        print("A run")
        run, tr, cfg = run_now(pg)
        status = api("/api/backtest/run/status")
        legs = {}
        for t in tr:
            for k in (LEG[t["condition"].split(" · ")[0]], "All legs"):
                q = legs.setdefault(k, [0, 0.0])
                q[0], q[1] = q[0] + 1, q[1] + t["net_pnl"]
        rows = {r[0]: r for r in table(pg, "[data-bb3-by-leg]") if len(r) == 6 and r[0].lower() != "leg"}
        check("TC-BB3-0053", status["error"] is None and cfg["call_rsi"] == 70 and cfg["weekend_cap"] == 500 and len(tr) >= 10
              and str(run.get("underlying") or "BANKNIFTY") == "BANKNIFTY",
              "Run backtest runs the form's settings on BankNifty and stores the run", (status["error"], run.get("underlying"), len(tr)))
        check("TC-BB3-0053", sorted(rows) == sorted(legs) and all(int(r[1]) == legs[k][0] and abs(num(r[3]) - legs[k][1]) <= 1 for k, r in rows.items()),
              "the table by leg adds up to the stored trades", (rows, legs))
        years = {r[0]: r for r in table(pg, "[data-bb3-by-year]") if len(r) == 6 and r[0].lower() != "year bought"}
        check("TC-BB3-0053", sorted(years) == ["2024", "All years"] and int(years["All years"][1]) == len(tr), "and the table by year", years)
        shot(pg, "bb3-result")
        body = pg.locator("body").inner_text()
        check("TC-BB3-0054", all(t["tradingsymbol"] in body and t["condition"] in body for t in tr), "every trade is listed with its leg and its BankNifty points")
        pg.locator("td button", has_text="▶").first.click()
        pg.wait_for_timeout(2500)
        chart = pg.locator("body").inner_text()
        check("TC-BB3-0055", "Beacon · " in chart and "BANKNIFTY spot" in chart and "unavailable" not in chart and "no spot bars" not in chart,
              "the play button opens the chart of the trade, on the BankNifty index", chart[-900:])
        shot(pg, "bb3-chart")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        check("TC-BB3-0055", pg.errors == [], "no script errors", pg.errors)

        print("Compare Runs")
        if pg.locator("[data-bb3-form]").count() == 0:
            pg.get_by_role("button", name=re.compile("^BB V3")).click()
        field(pg, "Calls", "RSI above").fill("75")
        run_now(pg)
        # ── LIVE_FILL_20261229 ── a run stored before the fill setting: the first run again, without it
        runs = api("/api/backtest/runs")
        c0 = runs["runs"][-1]["config"]
        c1 = {k: v for k, v in (json.loads(c0) if isinstance(c0, str) else c0).items() if k != "fill_moment"}
        runs["runs"].append(dict(runs["runs"][-1], run_id="before-the-fill-setting", config=json.dumps(c1) if isinstance(c0, str) else c1))
        pg.route(re.compile(r"/api/backtest/runs(\?.*)?$"), lambda r: r.fulfill(json=runs))
        pg.get_by_role("button", name="Compare Runs", exact=True).click()
        pg.wait_for_timeout(700)
        pg.get_by_role("button", name="Show the main settings", exact=True).first.click()
        pg.wait_for_timeout(300)
        text = pg.locator("body").inner_text()
        check("TC-BB3-0056", "L (study defaults)" in text and "cRSI 75" in text and "BB3" in text, "Compare Runs names the study's L, and the other run by what differs", text[:700])
        check("TC-BB3-0180", cfg["fill_moment"] == "open" and "L (study defaults) · fill close" in text, "a run stores its fill; a run stored before the setting says 'fill close'", text[:1200])
        shot(pg, "bb3-compare")
        check("TC-BB3-0056", pg.errors == [], "no script errors there", pg.errors)
        pg.context.close()

        print("The fill moment")                                           # ── LIVE_FILL_20261229 ──
        pg = open_page(b, 1440, 900, "dark", stored=("scalp_backtest_bb_v3", {"call_rsi": 72}))
        sel = field(pg, "Option and size", "Buys and timed sales at")
        check("TC-BB3-0179", sel.input_value() == "close" and "get the close of the minute after the signal" in said(pg), "a form with settings of its own, kept from before the setting, stays on the minute's close and says so", said(pg)[-300:])
        sel.select_option(label="Next open (as live)")
        check("TC-BB3-0179", "get the open of the minute after the signal, the moment live trades" in said(pg), "one choice brings the live moment", said(pg)[-300:])
        pg.context.close()
        pg = open_page(b, 1440, 900, "dark", stored=("scalp_backtest_bb_v3", {"lots": 10}))
        check("TC-BB3-0179", field(pg, "Option and size", "Buys and timed sales at").input_value() == "open", "an untouched form kept from before opens on the live moment")
        pg.context.close()

        print("Widths, themes and the standard licence")
        for w, theme in ((1440, "light"), (1100, "dark"), (390, "dark")):
            pg = open_page(b, w, 900, theme)
            over = pg.evaluate(OVER)
            check("TC-BB3-0057", over == [] and pg.errors == [], f"{w} px, {theme}: no field runs off the page", (over[:5], pg.errors))
            shot(pg, f"bb3-form-{w}-{theme}")
            pg.context.close()
        pg = open_page(b, 1440, 900, "dark", level="user")
        pg.wait_for_timeout(1500)
        check("TC-BB3-0058", pg.get_by_role("button", name=re.compile("^BB V3")).count() == 0 and "Bollinger" not in pg.locator("body").inner_text(),
              "a standard licence gets no Backtest page, so no Beacon form or rule")
        shot(pg, "bb3-standard")
        pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
    sys.exit(1 if fails else 0)


main()
