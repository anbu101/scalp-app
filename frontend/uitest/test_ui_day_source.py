"""
test_ui_day_source.py — DAY_SOURCE_20261226: what Backtest says about where a day's candles come from (Run tab) and what
the NIFTY download from Dhan left alone (Backfill tab). Real browser, BUILT frontend; the answers of the backend are fixed
here, so no history, no Dhan and no token is needed. Like test_ui_bnf_backfill.py it may run while Scalp is open: the page
is served on a port of its own.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_day_source.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
"""
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
SHOTS = os.environ.get("SHOTS") or (sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else "")
CHROME = os.environ.get("CHROME") or next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",) if os.path.exists(c)), None)
fails, N = [], [0]
COV = {"underlying": "NIFTY", "available": True, "date_from": "2020-08-03", "date_to": "2026-12-24", "full_chain_to": "2026-08-31", "downloaded_to": "2026-10-22", "seam_ok": True, "recorded_ready": True,
       "recorded_from": "2026-09-02", "recorder_from": "2026-09-01", "recorded_to": "2026-12-24",
       "partial_days": ["2026-09-04", "2026-10-16"],
       "downloaded_days": ["2026-09-03", "2026-09-10", "2026-09-11", "2026-09-21", "2026-09-24", "2026-09-25", "2026-09-29", "2026-10-21", "2026-10-22"]}
DHAN = {"running": False, "creds_set": True, "client_id": "1100000000", "progress": None, "pct": None, "error": None, "elapsed_s": 0, "eta_s": None,
        "result": {"rows_upserted": 187432, "days_covered": 9, "expiries": ["2026-09-08", "2026-09-15", "2026-09-29", "2026-10-27"], "requests": 412,
                   "days_already": 3, "days_recorded": 65, "days_closed": ["2026-10-02", "2026-10-20"], "days_failed": ["2026-10-16"], "errors": []}}
# the lines this change wrote: at phone width only these are judged (Backtest is not a phone page; its tab row is wider than a phone)
MINE = """() => [...document.querySelectorAll('[role=status], div, span')].filter(e => /day by day|days were already stored|left as it is|keeps them/.test(e.textContent)
  && e.children.length < 12 && e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().width <= innerWidth && e.getBoundingClientRect().right > innerWidth + 1)
  .map(e => e.tagName + ' ' + e.textContent.slice(0, 40))"""
OVER = "() => [...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1 && getComputedStyle(e).position !== 'fixed').map(e => e.tagName + ' ' + e.textContent.slice(0, 40))"


def check(tc, ok, name, note=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  — {str(note)[:500]}" if note and not ok else ""))
    if not ok:
        fails.append(tc)


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, f"{name}.png"), full_page=True)


def open_page(b, w, h, theme, cov, level="admin"):
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata")
    pg = ctx.new_page()
    pg.set_default_timeout(8000)
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}');")
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level=level)))
    pg.route("**/api/app/settings", lambda r: r.fulfill(json={"theme": theme, "settings": {"pages": {"backtest": True}}, "pages": {"backtest": True}}))
    pg.route("**/api/backtest/coverage*", lambda r: r.fulfill(json=cov))
    pg.route("**/api/backtest/dhan/status", lambda r: r.fulfill(json=DHAN))
    pg.goto("http://preview.test:47321/#/backtest")
    return pg


def dates(pg):
    """A range that reaches past the downloaded months, as a user would type it."""
    box = pg.locator("input[type=date]")
    box.nth(0).wait_for(timeout=15000)
    box.nth(0).fill("2026-08-03")
    box.nth(1).fill("2026-12-24")
    pg.get_by_text("VET V1", exact=True).click()          # SCALP V1 (the first card) reads Dhan data only and has a note of its own


def note(pg):
    return pg.get_by_role("status").filter(has_text="Data:")


def main():
    from playwright.sync_api import sync_playwright
    U.start(PORT)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
            f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        print("Run tab")
        pg = open_page(b, 1440, 1000, "dark", COV)
        dates(pg)
        note(pg).wait_for(timeout=15000)
        t = " ".join(note(pg).inner_text().split())
        check("TC-DSRC-0031", "Data: Dhan up to 2026-08-31. After that, day by day: recorded (Kite) where this computer recorded the whole day (from 2026-09-02), "
              "otherwise the Dhan download when it holds the day. Queued runs too." in t,
              "the note under the dates says where each day's candles come from", t)
        check("TC-DSRC-0031", "From the download: 09-03, 09-10, 09-11, 09-21, 09-24, 09-25, 09-29, 10-21, 10-22." in t
              and "Left out (neither holds the whole day): 09-04, 10-16." in t and "Skipped (partly recorded)" not in t,
              "it names the days read from the download and the days that are left out", t)
        shot(pg, "run-note-1440-dark")
        pg.context.close()
        pg = open_page(b, 1440, 1000, "dark", dict(COV, downloaded_days=[], partial_days=[]))
        dates(pg)
        note(pg).wait_for(timeout=15000)
        t = " ".join(note(pg).inner_text().split())
        check("TC-DSRC-0031", "From the download" not in t and "Left out" not in t and "day by day" in t, "with no such day in the range the two lists are not shown", t)
        pg.context.close()

        print("Backfill tab")
        pg = open_page(b, 1440, 1000, "dark", COV)
        pg.get_by_role("button", name="Backfill", exact=True).click(timeout=15000)
        pg.get_by_text("days were already stored").wait_for(timeout=15000)
        body = " ".join(pg.locator("body").inner_text().split())
        check("TC-DSRC-0032", "A day that is already stored, or that this computer recorded whole, is left as it is, so a stopped download simply goes on." in body
              and "From 1 Sep 2026 a day that already holds its spot candles keeps them." in body,
              "the NIFTY options and spot downloads say which days they leave alone", body[:300])
        check("TC-DSRC-0032", "1,87,432 rows · 9 days · 4 expiries" in body and "· 3 days were already stored · 65 recorded days left as they are · 2 days the market was shut "
              "· 1 day not stored (run it again for it)" in body,
              "after a download the line says what was stored, what was already there, what was left alone and what is still missing", body[body.find("Done"):][:400])
        shot(pg, "backfill-1440-dark")
        pg.context.close()

        print("Widths, themes, standard user")
        for w, theme in ((1440, "light"), (1100, "dark"), (390, "dark")):
            pg = open_page(b, w, 900, theme, COV)
            dates(pg)
            note(pg).wait_for(timeout=15000)
            over_run = pg.evaluate(OVER if w > 390 else MINE)
            shot(pg, f"run-note-{w}-{theme}")
            pg.get_by_role("button", name="Backfill", exact=True).click(timeout=15000)
            pg.get_by_text("days were already stored").wait_for(timeout=15000)
            over_bf = pg.evaluate(OVER if w > 390 else MINE)
            check("TC-DSRC-0033", over_run == [] and over_bf == [] and pg.errors == [], f"{w} px, {theme}: the note and the download lines stay inside the page, no script error",
                  (over_run[:4], over_bf[:4], pg.errors))
            shot(pg, f"backfill-{w}-{theme}")
            pg.context.close()
        pg = open_page(b, 1440, 900, "dark", COV, level="user")
        pg.wait_for_timeout(2500)
        body = " ".join(pg.locator("body").inner_text().split())
        check("TC-DSRC-0033", pg.errors == [] and pg.get_by_role("button", name="Backfill", exact=True).count() == 0,
              "a standard user has no Backfill tab, as before, and no script error", (pg.errors, body[:200]))
        shot(pg, "run-note-1440-standard")
        pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
    sys.exit(1 if fails else 0)


main()
