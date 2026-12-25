"""
test_ui_fib.py — FIB_V1_20261224: the Fibonacci breakout on the Backtest page. Real browser, BUILT frontend, the REAL
/api/backtest routes and runner on a throw-away price table. Like test_ui_statement.py it may run while Scalp is open:
the page is served on a port of its own, and the browser is told to send :47321 there and every other host nowhere.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_fib.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import re
import socket
import sys
import time
import urllib.request
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
from app.api.backtest_routes import router as backtest                 # noqa: E402
from app.backtest.fib.fixture_market import market, sessions           # noqa: E402
from app.utils.app_paths import APP_HOME                               # noqa: E402

assert str(APP_HOME).startswith(U.TMP), APP_HOME
DAYS = sessions(date(2025, 12, 22), 14)                                # over the new year: two rows in the points table
(APP_HOME / "backtest").mkdir(parents=True, exist_ok=True)
market(str(APP_HOME / "backtest" / "backtest.db"), DAYS, 5).close()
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


OVER = """() => [...document.querySelectorAll('[data-fib-form] *, [data-fib-points] *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1
  && !e.closest('[data-fib-points]')).map(e => e.tagName + ' ' + e.textContent.slice(0, 40))"""
form = lambda pg: pg.locator("[data-fib-form]")                        # noqa: E731
said2 = lambda pg: pg.locator("[data-fib-sentence]").inner_text()      # noqa: E731
field = lambda pg, label: form(pg).locator(f"xpath=.//span[normalize-space(text())='{label}']/following::*[self::input or self::select][1]")   # noqa: E731


def open_page(b, w, h, theme):
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata")
    pg = ctx.new_page()
    pg.set_default_timeout(8000)
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}');")
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level="admin")))
    pg.route("**/api/app/settings", lambda r: r.fulfill(json={"theme": theme, "settings": {"pages": {"backtest": True}}, "pages": {"backtest": True}}))
    pg.goto("http://preview.test:47321/#/backtest")
    pg.get_by_role("button", name=re.compile("^FIB V1")).click(timeout=15000)
    form(pg).wait_for(timeout=10000)
    return pg


def main():
    from playwright.sync_api import sync_playwright
    U.start(PORT)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
            f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        pg = open_page(b, 1440, 1000, "dark")
        print("The form")
        said = lambda: pg.locator("[data-fib-sentence]").inner_text()   # noqa: E731
        check("TC-FIB-0044", "closes past 0.618 / 0.382" in said() and "buy ATM" in said(), "the page opens on the studied rule and says it in words", said())
        shot(pg, "fib-form")
        form(pg).get_by_role("button", name="3 · Stop at 0.5", exact=True).click()
        one = said()
        form(pg).get_by_role("button", name="Reset all fields").click()
        check("TC-FIB-0044", "0.5" in one and "0.382 / 0.618" in said(), "a rule button changes the stop in the words, Reset brings the first values back", (one, said()))
        before = form(pg).locator("input, select").count()
        sel = form(pg).locator("select").filter(has=pg.locator("option[value=SELL]"))
        sel.select_option("SELL")
        more = form(pg).locator("input, select").count()
        check("TC-FIB-0045", more > before and "sell the other side" in said() and "hedge" in said(), "choosing to sell shows the hedge fields", (before, more, said()))
        sel.select_option("BUY")
        check("TC-FIB-0045", form(pg).locator("input, select").count() == before, "and buying hides them again")

        print("A run")
        for i, d in ((0, DAYS[0]), (1, DAYS[-1])):
            pg.locator("input[type=date]").nth(i).fill(str(d))
        field(pg, "Trigger candle (min)").fill("5")
        pg.get_by_role("button", name=re.compile("Run backtest", re.I)).first.click()
        pg.locator("[data-fib-points]").wait_for(timeout=40000)
        pg.wait_for_timeout(500)
        res = api("/api/backtest/run/status")
        run = api("/api/backtest/runs")["runs"][0]
        got = api(f"/api/backtest/runs/{run['run_id']}")
        tr = got["trades"]
        cfg = got["run"]["config"] if "run" in got else got["config"]
        cfg = json.loads(cfg) if isinstance(cfg, str) else cfg
        rows = [[c.strip() for c in r.split("\t")] for r in pg.locator("[data-fib-points]").inner_text().splitlines() if re.match(r"^(20\d\d|All)", r)]
        want = {}
        for t in tr:
            y = time.strftime("%Y", time.gmtime(t["entry_ts"] + 19800))
            for k in (y, "All"):
                want.setdefault(k, [0, 0.0])
                want[k][0] += 1
                want[k][1] += float(re.search(r"= ([+-][\d.]+) pts", t["condition"])[1])
        num = lambda s: float(s.replace(",", "").replace("−", "-").replace("+", ""))   # noqa: E731
        check("TC-FIB-0046", res["error"] is None and cfg["trigger_minutes"] == 5 and len(tr) > 10, "Run backtest runs the settings of the form and stores the run", (res["error"], cfg.get("trigger_minutes"), len(tr)))
        check("TC-FIB-0046", len(want) == 3 and [r[0] for r in rows] == ["2025", "2026", "All"] and all(int(r[1]) == want[r[0]][0] and abs(num(r[3]) - want[r[0]][1]) <= .51 for r in rows),
              "the points table adds up to the stored trades, year by year", (rows, want))
        shot(pg, "fib-summary")
        body = pg.locator("body").inner_text()
        check("TC-FIB-0046", "15m/5m" in body or "5-minute candle closes" in body or "Trigger" in body, "the result says which candles were used")
        check("TC-FIB-0047", all(t["tradingsymbol"] in body and t["condition"] in body for t in tr), "every trade is listed with its Nifty points")
        pg.locator("td button", has_text="▶").first.click()
        pg.wait_for_timeout(2500)
        chart = pg.locator("body").inner_text()
        check("TC-FIB-0048", "15m opening candle · 5m closes past 0.618" in chart and "unavailable" not in chart, "the play button opens the chart of the trade, with its rule", chart[-900:])
        shot(pg, "fib-chart")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        if pg.get_by_role("button", name=re.compile("Entry Conditions", re.I)).count() == 0:
            pg.get_by_role("button", name=re.compile("Close|Back|✕", re.I)).first.click()
        pg.get_by_role("button", name=re.compile("Entry Conditions", re.I)).first.click()
        pg.wait_for_timeout(300)
        cond = pg.locator("body").inner_text()
        check("TC-FIB-0047", "Cross up" in cond and "Cross down" in cond and " pts" not in cond, "Entry Conditions groups the trades by kind of entry, not one line per trade")
        shot(pg, "fib-conditions")
        check("TC-FIB-0048", pg.errors == [], "no script errors", pg.errors)

        print("Compare and Queue")
        pg.get_by_role("button", name="Queue", exact=True).click()
        pg.get_by_role("button", name=re.compile("Stage a sweep")).click()
        pg.get_by_role("button", name="Stop level", exact=True).first.click()
        pg.locator("input[placeholder*='0.382']").first.fill("0.236, 0.382, 0.5")
        pg.wait_for_timeout(300)
        shot(pg, "fib-sweep")
        pg.get_by_role("button", name=re.compile("start", re.I)).filter(has_not_text="Start queue (0)").last.click()
        end = time.time() + 40
        while time.time() < end and len(api("/api/backtest/runs")["runs"]) < 4:
            time.sleep(.5)
        got = [api(f"/api/backtest/runs/{q['run_id']}") for q in api("/api/backtest/runs")["runs"][:3]]
        conf = [(g.get("run") or g)["config"] for g in got]
        lv = sorted((json.loads(c) if isinstance(c, str) else c)["stop_level"] for c in conf)
        check("TC-FIB-0050", lv == [.236, .382, .5], "a sweep over three stop levels becomes three stored runs", lv)
        pg.get_by_role("button", name="Compare Runs", exact=True).click()
        pg.wait_for_timeout(700)
        shot(pg, "fib-compare")
        text = pg.locator("body").inner_text()
        # ── UI_ONE_LOOK_20261225 ── (TD-360, finding 27) closed, a run says only what sets it apart; opened, all its settings in short
        check("TC-FIB-0048", all(f"Stop level {v}" in text for v in (.236, .382, .5)) and "ent 0.618" not in text, "Compare Runs says what sets each run apart", text[:600])
        pg.get_by_role("button", name="Show the main settings", exact=True).first.click()
        pg.wait_for_timeout(300)
        text = pg.locator("body").inner_text()
        check("TC-FIB-0048", all(f"15m/5m · ent 0.618 · SL {v} · 2x · ATM" in text for v in (.236, .382, .5)), "opened, it shows the settings of the run in short", text[:600])
        check("TC-FIB-0048", pg.errors == [], "no script errors there", pg.errors)
        pg.context.close()

        print("Several rules in one run")                              # FIB_RULES_20261225
        pg = open_page(b, 1440, 1000, "dark")
        for i, d in ((0, DAYS[0]), (1, DAYS[-1])):
            pg.locator("input[type=date]").nth(i).fill(str(d))
        field(pg, "Trigger candle (min)").fill("5")
        btn = lambda name: form(pg).get_by_role("button", name=name, exact=True)   # noqa: E731
        card = lambda q: pg.locator(f"[data-fib-rule={q}]")            # noqa: E731
        btn("4 · Stop 0.5, wider target").click()
        btn("+ Rule 7").click()
        btn("+ Rule 6").click()
        shot(pg, "fib-rules-form")
        check("TC-FIB-0062", "Rule B: 7 · Above one, below zero" in card("B").inner_text() and "Rule C: 6 ·" in card("C").inner_text() and "3 rules in one run, each rule trades on its own" in said2(pg),
              "rule 4 with + Rule 7 and + Rule 6: a card for each, and the words say 3 rules", said2(pg))
        card("C").get_by_label("Change another setting of rule C").select_option(label="Multiple")
        card("C").locator("xpath=.//span[text()='Multiple']/following::input[1]").fill("3")
        multiple = card("C").inner_text()
        card("C").get_by_role("button", name="Remove").click()
        box = form(pg).get_by_placeholder("0.618, 0.764, 1")
        box.fill("0.7, abc")
        btn("Add one rule per value").click()
        wrong = '"abc" is not a number' in form(pg).inner_text() and card("C").count() == 0
        box.fill("0.618, 0.7, 0.8")
        btn("Add one rule per value").click()
        check("TC-FIB-0063", "3x target" in multiple and wrong and card("D").count() == 1 and "Entry level 0.7" in card("C").inner_text(),
              "a card can change any setting and be removed; a list of levels adds one rule for each new level, a wrong one adds none", (multiple, wrong, card("C").count()))
        n0 = len(api("/api/backtest/runs")["runs"])
        pg.get_by_role("button", name=re.compile("Run backtest", re.I)).first.click()
        pg.locator("[data-fib-by-rule]").wait_for(timeout=40000)
        pg.wait_for_timeout(500)
        runs = api("/api/backtest/runs")["runs"]
        tr = api(f"/api/backtest/runs/{runs[0]['run_id']}")["trades"]
        table = lambda sel: [[c.strip() for c in r.split("\t")] for r in pg.locator(sel).inner_text().splitlines()]   # noqa: E731
        rows = {r[0][0] if r[0] != "All rules together" else "All": r for r in table("[data-fib-by-rule]") if len(r) == 7 and r[0] != "Rule" and not r[0].isupper()}
        want = {}
        for t in tr:
            for k in (t["condition"][0], "All"):
                q = want.setdefault(k, [0, 0.0, 0.0])
                q[0], q[1], q[2] = q[0] + 1, q[1] + float(re.search(r"= ([+-][\d.]+) pts", t["condition"])[1]), q[2] + t["net_pnl"]
        check("TC-FIB-0064", len(runs) == n0 + 1 and sorted(rows) == ["A", "All", "B", "C", "D"] and all(int(r[1]) == want[k][0] and abs(num(r[3]) - want[k][1]) <= .51 and abs(num(r[5]) - want[k][2]) <= .51 for k, r in rows.items()),
              "one stored run; its table has a line for every rule that adds up to the stored trades", (rows, want))
        shot(pg, "fib-rules-result")
        pg.locator("[data-fib-by-rule]").get_by_role("button", name=re.compile("^B ·")).click()
        years = [r for r in table("[data-fib-points]") if r[0] == "All"][0]
        check("TC-FIB-0064", int(years[1]) == want["B"][0] and "rule B" in pg.locator("[data-fib-years-of]").inner_text(), "a click on rule B shows the years of rule B", years)
        pg.locator("td button", has_text="▶").first.click()
        pg.wait_for_timeout(2500)
        chart = pg.locator("body").inner_text()
        check("TC-FIB-0064", re.search(r"rule [A-D] · 15m opening candle · 5m closes past", chart) and re.search(rf"/ {len(tr)}\b", chart) and pg.errors == [], "the chart of a trade names its rule and counts every trade of every rule as one of its own; no script errors", (pg.errors, chart[-500:]))
        shot(pg, "fib-rules-chart")
        pg.reload()
        pg.get_by_role("button", name=re.compile("^FIB V1")).click(timeout=15000)
        check("TC-FIB-0063", card("D").count() == 1, "the rules are still there after a reload")
        pg.context.close()

        print("Widths and themes")
        for w, theme in ((1440, "light"), (1100, "dark"), (390, "dark")):
            pg = open_page(b, w, 900, theme)
            for k in ("+ Rule 4", "+ Rule 7"):                        # with two rule cards open
                form(pg).get_by_role("button", name=k, exact=True).click()
            over = pg.evaluate(OVER)
            check("TC-FIB-0049", over == [] and pg.errors == [], f"{w} px, {theme}: no field runs off the page", (over[:5], pg.errors))
            shot(pg, f"fib-form-{w}-{theme}")
            pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
    sys.exit(1 if fails else 0)


main()
