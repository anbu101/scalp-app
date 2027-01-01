"""
test_ui_snx.py — SNX_V1_20261228 (TD-390), SNX_WEEKEND_20261229 (TD-406), SNX_LOT25_20270101 (TD-437): SNX_V1 "Sphinx" on the Backtest page. Real browser, BUILT frontend, the REAL
/api/backtest routes and runner on a made-up market of Sensex, NIFTY and BankNifty (backend/app/backtest/snx/fixture_snx.py).
Like test_ui_bb3.py it may run while Scalp is open: the page is served on a port of its own, and the browser is told to
send :47321 there and every other host nowhere.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_snx.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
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
from app.backtest.snx import fixture_snx as FX                         # noqa: E402
from app.backtest.snx import sphinx_data as SD                         # noqa: E402
from app.utils.app_paths import APP_HOME                               # noqa: E402

assert str(APP_HOME).startswith(U.TMP), APP_HOME
(APP_HOME / "backtest").mkdir(parents=True, exist_ok=True)
M = FX.market(APP_HOME / "backtest")
# the made-up market has its own early days, its own recorder start and its own wrong BankNifty contract
SD.NIFTY_EARLY_DAYS, SD.RECORDER_FROM, SD.NOT_MONTHLY = M["early"], FX.REC_FROM, frozenset((FX.BAD_MONTHLY,))
DAYS = [d for d in FX.sessions() if d != FX.SHORT]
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
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  — {str(note)[:500]}" if note and not ok else ""))
    if not ok:
        fails.append(tc)


def api(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=20) as r:
        return json.loads(r.read())


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, f"{name}.png"), full_page=True)


OVER = """() => [...document.querySelectorAll('[data-snx-form] *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1)
  .map(e => e.tagName + ' ' + e.textContent.slice(0, 40))"""
form = lambda pg: pg.locator("[data-snx-form]")                        # noqa: E731
said = lambda pg: pg.locator("[data-snx-sentence]").inner_text()      # noqa: E731


def field(pg, section, label):
    """The input under a label, inside one section of the form (two of them share labels)."""
    return form(pg).locator(f"xpath=.//div[normalize-space(text())='{section}']/following-sibling::div[1]"
                            f"//span[normalize-space(text())='{label}']/following::*[self::input or self::select][1]")


def open_page(b, w, h, theme, level="admin", stored=None):
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata")
    pg = ctx.new_page()
    pg.set_default_timeout(8000)
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}');")
    if stored:                                                         # ── SNX_WEEKEND_20261229 ── what this browser kept from before
        pg.add_init_script(f"localStorage.setItem({json.dumps(stored[0])}, {json.dumps(json.dumps(stored[1]))});")
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level=level)))
    pg.route("**/api/app/settings", lambda r: r.fulfill(json={"theme": theme, "settings": {"pages": {"backtest": True}}, "pages": {"backtest": True}}))
    pg.goto("http://preview.test:47321/#/backtest")
    if level == "admin":
        pg.get_by_role("button", name=re.compile("^SNX V1")).click(timeout=15000)
        form(pg).wait_for(timeout=10000)
    return pg


def run_now(pg):
    for i, d in ((0, DAYS[0]), (1, DAYS[-1])):
        pg.locator("input[type=date]").nth(i).fill(str(d))
    n0 = len(api("/api/backtest/runs")["runs"])
    pg.get_by_role("button", name=re.compile("Run backtest", re.I)).first.click()
    end = time.time() + 240                                            # the first run reads the three option chains
    while time.time() < end and len(api("/api/backtest/runs")["runs"]) == n0 and not (api("/api/backtest/run/status") or {}).get("error"):
        time.sleep(.5)
    pg.locator("[data-snx-by-leg]").wait_for(timeout=20000)
    pg.wait_for_timeout(500)
    run = api("/api/backtest/runs")["runs"][0]
    got = api(f"/api/backtest/runs/{run['run_id']}")
    meta = got.get("run") or got
    cfg = meta["config"] if not isinstance(meta.get("config"), str) else json.loads(meta["config"])
    return run, got["trades"], cfg


def table(pg, sel):
    return [[c.strip() for c in r.split("\t")] for r in pg.locator(sel).inner_text().splitlines()]


num = lambda s: float(s.replace("₹", "").replace(",", "").replace("−", "-").replace("+", "").replace("%", ""))   # noqa: E731
LEG = {"Weekend trade": "Weekend trades", "Evening trade": "Evening trades", "Morning breakout": "Morning breakouts", "Range break": "Range breaks"}


def main():
    from playwright.sync_api import sync_playwright
    U.start(PORT)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
            f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        pg = open_page(b, 1440, 1000, "dark")
        print("The form")
        s0 = said(pg)
        chip = lambda: form(pg).get_by_role("button", name=re.compile("study's rules"))   # noqa: E731
        check("TC-SPHUI-0060", chip().inner_text() == "The study's rules" and "at 15:14 Sensex, NIFTY and BankNifty have all moved the same way" in s0 and "sold at 09:16 of the next session" in s0
              and s0.startswith("Weekend trade: when the next session is 2 or more days away") and "sold at 09:20 of the next session" in s0 and "Evening trade, on all other days" in s0 and "until 12:00 a 3" in s0
              and "Yesterday rule for the morning breakout and the range break: after a close more than 1.2" in s0 and "stop 12%, target 100%, out by 15:01" in s0 and "stop 25%, out by 15:11" in s0 and "One trade at a time" in s0,
              "the page opens on the study's rules and says the four trades and the yesterday rule in words", s0)
        shot(pg, "snx-form")
        field(pg, "Morning breakout", "Stop % under the buy").fill("15")
        one, label = said(pg), chip().inner_text()
        chip().click()
        check("TC-SPHUI-0061", "stop 15%, target 100%" in one and label == "Back to the study's rules" and "stop 12%, target 100%" in said(pg) and chip().inner_text() == "The study's rules",
              "a change shows in the words and on the button; the button brings the study's rules back", (one, label))
        before = form(pg).locator("input, select").count()
        field(pg, "Evening trade", "Evening trade").select_option(label="Off")
        fewer = form(pg).locator("input, select").count()
        check("TC-SPHUI-0062", fewer == before - 4 and "Evening trade off." in said(pg) and field(pg, "Evening trade", "Read at").count() == 1,
              "one trade off hides its fields and the words say so; 'Read at' stays, the weekend trade reads at the same minute", (before, fewer, said(pg)))
        # ── SNX_WEEKEND_20261229 ──
        field(pg, "Weekend trade", "Weekend trade").select_option(label="Off")
        none = form(pg).locator("input, select").count()
        check("TC-SPHUI-0095", none == before - 9 and said(pg).startswith("Weekend trade off. Evening trade off.") and field(pg, "Evening trade", "Read at").count() == 0,
              "with the weekend trade off too its four fields go, and 'Read at' with them", (before, none, said(pg)))
        field(pg, "Weekend trade", "Weekend trade").select_option(label="On")
        field(pg, "Option, size and limits", "Yesterday rule (x day range)").fill("0")
        check("TC-SPHUI-0095", "Yesterday" not in said(pg), "0 switches the yesterday rule off, also in the words", said(pg))
        field(pg, "Option, size and limits", "Yesterday rule (x day range)").fill("1.2")
        field(pg, "Evening trade", "Evening trade").select_option(label="On")
        check("TC-SPHUI-0062", form(pg).locator("input, select").count() == before, "and on shows them again")
        check("TC-SPHUI-0062", pg.get_by_text("Lot compounding", exact=False).count() == 0 or not pg.get_by_text("Lot compounding", exact=False).first.is_visible(),
              "Sphinx trades fixed lots: no lot compounding box")

        # ── SNX_LOT25_20270101 ── the units of a lot stand beside the lots, at the head of their block
        size = "Option, size and limits"
        first = [x.strip().capitalize() for x in form(pg).locator(f"xpath=.//div[normalize-space(text())='{size}']/following-sibling::div[1]").inner_text().split("\n") if x.strip()][:2]
        units, was = field(pg, size, "Units per lot"), "Each buys 10 lots of 25 units = 250 units." in said(pg)
        a, b_ = field(pg, size, "Lots").bounding_box(), units.bounding_box()
        words, at = {}, units.input_value()
        for v in ("30", "", "0", "25"):
            units.fill(v)
            words[v] = re.search(r"Each buys [^.]*\.", said(pg)).group(0)
        check("TC-SPHUI-0118", first == ["Lots", "Units per lot"] and abs(a["y"] - b_["y"]) < 1 and b_["x"] > a["x"] and at == "25" and was
              and words == {"30": "Each buys 10 lots of 30 units = 300 units.", "": "Each buys 10 lots of 20 units, 25 from the contract of 7 January 2027.",
                            "0": "Each buys 10 lots of 20 units, 25 from the contract of 7 January 2027.", "25": "Each buys 10 lots of 25 units = 250 units."},
              "the form has Lots and Units per lot side by side at the head of their block, 25 at first, and the words follow a change", (first, at, was, words, a, b_))
        shot(pg, "snx-form-units")

        print("A run")
        run, tr, cfg = run_now(pg)
        status = api("/api/backtest/run/status")
        legs = {}
        for t in tr:
            for k in (LEG[t["condition"].split(" · ")[0]], "All trades"):
                q = legs.setdefault(k, [0, 0.0])
                q[0], q[1] = q[0] + 1, q[1] + t["net_pnl"]
        rows = {r[0]: r for r in table(pg, "[data-snx-by-leg]") if len(r) == 6 and r[0].lower() != "kind of trade"}
        check("TC-SPHUI-0063", status["error"] is None and cfg["break_gauge"] == 1.25 and cfg["evening_read"] == "15:14" and cfg["weekend_on"] is True and cfg["yesterday_max"] == 1.2 and cfg["morning_until"] == "12:00" and cfg["slippage_pct"] == 0.0025 and len(tr) >= 5
              and str(run.get("underlying") or "SENSEX") == "SENSEX" and all(t["qty"] == 250 for t in tr) and cfg["lot_size"] == 25,
              "Run backtest runs the form's settings on Sensex, 250 units a trade, and stores the run with its 25 units a lot", (status["error"], run.get("underlying"), len(tr), {t["qty"] for t in tr}))
        check("TC-SPHUI-0063", sorted(rows) == sorted(legs) and all(int(r[1]) == legs[k][0] and abs(num(r[3]) - legs[k][1]) <= 1 for k, r in rows.items()),
              "the table by kind of trade adds up to the stored trades", (rows, legs))
        years = {r[0]: r for r in table(pg, "[data-snx-by-year]") if len(r) == 6 and r[0].lower() != "year bought"}
        check("TC-SPHUI-0063", sorted(years) == ["2024", "All years"] and int(years["All years"][1]) == len(tr), "and the table by year", years)
        shot(pg, "snx-result")
        body = pg.locator("body").inner_text()
        check("TC-SPHUI-0064", all(t["tradingsymbol"] in body and t["condition"] in body for t in tr), "every trade is listed with its kind and its Sensex points")
        lots = lambda q: pg.locator(f"td[title='qty {q}']").all_inner_texts()   # noqa: E731
        check("TC-SPHUI-0119", "10 × 25 units = 250" in body and lots(250) == ["10L"] * len(tr), "the run's settings say 10 × 25 units = 250, and every row of the trades 10 lots", (lots(250)[:5], len(tr)))
        pg.locator("td button", has_text="▶").first.click()
        pg.wait_for_timeout(2500)
        chart = pg.locator("body").inner_text()
        check("TC-SPHUI-0065", "Sphinx · " in chart and "SENSEX spot" in chart and "unavailable" not in chart and "no spot bars" not in chart,
              "the play button opens the chart of the trade, on the Sensex index", chart[-900:])
        shot(pg, "snx-chart")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        check("TC-SPHUI-0065", pg.errors == [], "no script errors", pg.errors)
        pg.get_by_role("button", name="Breakdown", exact=True).first.click()
        pg.wait_for_timeout(500)
        parts = re.sub(r"\s+", " ", pg.locator("body").inner_text())
        check("TC-SPHUI-0080", re.search(rf"Instruments SENSEX {len(tr)} trades", parts, re.I) is not None, "the Breakdown tab calls the instrument SENSEX (it said OTHER)", parts[:900])
        pg.get_by_role("button", name="Summary", exact=True).first.click()

        print("A run as they were stored before 1 January 2027")         # ── SNX_LOT25_20270101 ──
        if form(pg).count() == 0:
            pg.get_by_role("button", name=re.compile("^SNX V1")).click()
        field(pg, size, "Units per lot").fill("0")
        _, t0, c0 = run_now(pg)
        same = lambda ts: [(t["tradingsymbol"], t["entry_ts"], t["exit_ts"], t["entry_price"], t["exit_price"]) for t in ts]   # noqa: E731
        text0 = pg.locator("body").inner_text()
        check("TC-SPHUI-0120", c0["lot_size"] == 0 and {t["qty"] for t in t0} == {200} and same(t0) == same(tr) and lots(200) == ["10L"] * len(t0) and "10 × 20 units, 25 from the contract of 7 January 2027" in text0,
              "with 0, as in every run stored before, the same trades have 200 units, 10 lots on every row, and the settings say 20 a lot", (c0["lot_size"], {t["qty"] for t in t0}, lots(200)[:5]))
        shot(pg, "snx-result-before")

        print("Compare Runs")
        if form(pg).count() == 0:
            pg.get_by_role("button", name=re.compile("^SNX V1")).click()
        field(pg, size, "Units per lot").fill("25")
        field(pg, "Range break", "Gauge at least").fill("1.5")
        run_now(pg)
        # ── SNX_WEEKEND_20261229 ── a run stored before the weekend trade: the first run again, without the new settings
        runs = api("/api/backtest/runs")
        c0 = runs["runs"][-1]["config"]
        new = ("weekend_on", "weekend_cap_pct", "weekend_sell", "weekend_ema", "weekend_gap_days", "yesterday_max", "fill_moment")
        c1 = {k: v for k, v in (json.loads(c0) if isinstance(c0, str) else c0).items() if k not in new}
        c1["lot_size"] = 0
        runs["runs"].append(dict(runs["runs"][-1], run_id="before-the-weekend-trade", config=json.dumps(c1) if isinstance(c0, str) else c1))
        pg.route(re.compile(r"/api/backtest/runs(\?.*)?$"), lambda r: r.fulfill(json=runs))
        pg.get_by_role("button", name="Compare Runs", exact=True).click()
        pg.wait_for_timeout(700)
        lists = pg.locator("body").inner_text()
        pg.get_by_role("button", name="Show the main settings", exact=True).first.click()
        pg.wait_for_timeout(300)
        text = pg.locator("body").inner_text()
        check("TC-SPHUI-0101", cfg["fill_moment"] == "open" and "yday off · fill close" in text, "a run stores its fill; a run stored before the setting says 'fill close'", text[:1200])
        check("TC-SPHUI-0066", "Edition 1 (study defaults)" in text and "bGauge 1.5" in text and "SNX" in text, "Compare Runs names the study's rules, and the other run by what differs", text[:900])
        check("TC-SPHUI-0096", "wkd off" in text and "yday off" in text and "undefined" not in text, "a run stored before the weekend trade says that it ran without it and without the yesterday rule", text[:1200])
        check("TC-SPHUI-0120", "Edition 1 (study defaults)" in text and "20 a lot, 25 from Jan 2027" in text and "Lot size 20, 25 from Jan 2027" in lists and "Lot size 25" in lists,
              "Compare Runs names the 20 of such a run and the 25 of the others", (text[:900], lists[:900]))
        shot(pg, "snx-compare")
        check("TC-SPHUI-0066", pg.errors == [], "no script errors there", pg.errors)
        pg.context.close()

        print("A form kept from before the weekend trade")                 # ── SNX_WEEKEND_20261229 ──
        pg = open_page(b, 1440, 900, "dark", stored=("scalp_backtest_snx_v1", {"morning_until": "13:30", "morning_target_pct": 75, "evening_on": False}))
        check("TC-SPHUI-0097", form(pg).get_by_role("button", name="The study's rules", exact=True).count() == 1 and "target 100%" in said(pg) and said(pg).startswith("Weekend trade: "),
              "is left alone: the page opens on the rules of today", said(pg))
        pg.context.close()

        print("A form kept from before the 25 units a lot")                # ── SNX_LOT25_20270101 ──
        pg = open_page(b, 1440, 900, "dark", stored=("scalp_backtest_snx_v2", {"lots": 3, "lot_size": 0, "break_gauge": 1.5, "fill_moment": "open"}))
        got = [field(pg, sec, k).input_value() for sec, k in ((size, "Units per lot"), (size, "Lots"), ("Range break", "Gauge at least"))]
        check("TC-SPHUI-0121", got == ["25", "3", "1.5"] and "Each buys 3 lots of 25 units = 75 units." in said(pg), "opens at 25 units a lot and keeps its other fields", (got, said(pg)[-300:]))
        field(pg, size, "Units per lot").fill("0")
        pg.reload()
        if form(pg).count() == 0:
            pg.get_by_role("button", name=re.compile("^SNX V1")).click(timeout=15000)
        form(pg).wait_for(timeout=10000)
        check("TC-SPHUI-0121", field(pg, size, "Units per lot").input_value() == "0" and pg.errors == [], "a 0 typed from now on is kept", (field(pg, size, "Units per lot").input_value(), pg.errors))
        pg.context.close()

        print("The fill moment")                                           # ── LIVE_FILL_20261229 ──
        pg = open_page(b, 1440, 900, "dark", stored=("scalp_backtest_snx_v2", {"morning_stop_pct": 15}))
        sel = field(pg, "Option, size and limits", "Buys and timed sales at")
        check("TC-SPHUI-0100", sel.input_value() == "close" and "get the close of the minute after the signal" in said(pg), "a form with settings of its own, kept from before the setting, stays on the minute's close and says so", said(pg)[-300:])
        sel.select_option(label="Next open (as live)")
        check("TC-SPHUI-0100", "get the open of the minute after the signal, the moment live trades" in said(pg), "one choice brings the live moment", said(pg)[-300:])
        pg.context.close()
        pg = open_page(b, 1440, 900, "dark", stored=("scalp_backtest_snx_v2", {"lots": 10}))
        check("TC-SPHUI-0100", field(pg, "Option, size and limits", "Buys and timed sales at").input_value() == "open", "an untouched form kept from before opens on the live moment")
        pg.context.close()

        print("Days without candles")                                      # ── INDEX_RECORDER_20261229 ──
        c = sqlite3.connect(APP_HOME / "backtest" / "corpus" / "BANKNIFTY.db")
        for d in DAYS[-3:]:
            c.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND grp_id<>(SELECT grp_id FROM bt_groups WHERE instrument_type='SPOT')", (FX.t915(d) - 600, FX.t915(d) + 86400 - 600 * 60))
        c.commit(), c.close()
        pg = open_page(b, 1440, 1000, "dark")
        run_now(pg)
        note = pg.locator("[data-run-notes]").inner_text()
        check("TC-SPHUI-0110", "Some market data is missing." in note and "BankNifty candles are missing for 21, 22 and 23 Aug 2024. The range break was judged on two indexes instead of three" in note
              and "Download them on Backtest, Backfill." in note, "the result names the days without BankNifty candles and says what the run did", note)
        with pg.expect_download() as dl:
            pg.get_by_role("button", name=re.compile("Download CSV")).first.click()
        csv = open(dl.value.path(), encoding="utf-8").read()
        check("TC-SPHUI-0111", "DATA NOTES\n\"BankNifty candles are missing for 21, 22 and 23 Aug 2024." in csv, "the CSV of the run says the same", csv[:900])
        for w, theme in ((1440, "dark"), (1100, "light"), (390, "dark")):
            pg.set_viewport_size({"width": w, "height": 900})
            pg.evaluate("t => document.documentElement.setAttribute('data-theme', t)", theme)
            pg.wait_for_timeout(400)
            box = pg.locator("[data-run-notes]").bounding_box()
            check("TC-SPHUI-0112", box["x"] >= 0 and box["x"] + box["width"] <= w + 1 and pg.errors == [], f"{w} px: the box stays on the page", (box, pg.errors))
            if SHOTS:
                pg.locator("[data-run-notes]").scroll_into_view_if_needed()
                pg.screenshot(path=os.path.join(SHOTS, f"snx-notes-{w}.png"))
        pg.context.close()

        print("Widths, themes and the standard licence")
        for w, theme in ((1440, "light"), (1100, "dark"), (390, "dark")):
            pg = open_page(b, w, 900, theme)
            over = pg.evaluate(OVER)
            check("TC-SPHUI-0067", over == [] and pg.errors == [], f"{w} px, {theme}: no field runs off the page", (over[:5], pg.errors))
            shot(pg, f"snx-form-{w}-{theme}")
            pg.context.close()
        pg = open_page(b, 1440, 900, "dark", level="user")
        pg.wait_for_selector(".boot-overlay", state="detached", timeout=30000)   # ── SNX_LOT25_20270101 ── the page itself, not the start screen in front of it
        pg.wait_for_selector("nav a", timeout=10000)
        pg.wait_for_timeout(800)
        body = pg.locator("body").inner_text()
        check("TC-SPHUI-0068", pg.get_by_role("button", name=re.compile("^SNX V1")).count() == 0 and not re.search("(Evening|Weekend) trade|units per lot", body, re.I)
              and pg.locator("nav a").count() > 0 and pg.locator("nav a", has_text="Backtest").count() == 0,
              "a standard licence gets no Backtest page, so no Sphinx form or rule", body[:400])
        shot(pg, "snx-standard")
        pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
