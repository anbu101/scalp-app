"""
test_ui_sensex_backfill.py — SENSEX_BACKFILL_20261227 (TD-375): the Sensex card on Backtest → Backfill. Real browser, BUILT
frontend, the REAL /api/backtest routes; Dhan and the download itself are fakes (no network, no token). Like
test_ui_bnf_backfill.py it may run while Scalp is open: the page is served on a port of its own.
BACKFILL_OUTAGE_20261227 (TD-381): TC-SNX-0033, the progress line while Dhan cannot be reached.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_sensex_backfill.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
"""
import os
import re
import socket
import sys
import time
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
import app.api.backtest_routes as R                                    # noqa: E402
import app.backtest.dhan.banknifty_backfill as B                       # noqa: E402
import app.backtest.dhan.sensex_backfill as S                          # noqa: E402
from app.utils.app_paths import APP_HOME                               # noqa: E402

assert str(APP_HOME).startswith(U.TMP), APP_HOME
(APP_HOME / "backtest").mkdir(parents=True, exist_ok=True)
STATE = {"creds": True, "free": 2.0, "mode": "ok", "asked": []}
R._load_dhan_creds = lambda: {"client_id": "1100000000", "access_token": "t"} if STATE["creds"] else None
S.free_gb = lambda path: STATE["free"]
B.free_gb = lambda path: STATE["free"]


def fake_run(**kw):
    STATE["asked"].append(kw)
    kw["progress_cb"]({"phase": "spot", "done": 2, "planned": 4, "rows": 1500, "chunk": "2026-12-01..2026-12-14"})
    time.sleep(1.6)
    # BACKFILL_OUTAGE_20261227 (TD-381): in "wait" mode Dhan has not been reachable for 200 seconds
    wait = {"asked": 30, "waited_s": 200, "waiting_s": 200, "wait_max_s": 1800} if STATE["mode"] == "wait" else {}
    kw["progress_cb"]({"phase": "options", "done": 30, "planned": 84, "rows": 123456, "chunk": "2026-12-21..2026-12-22", "series": "weekly", **wait})
    for _ in range(40 if STATE["mode"] == "slow" else 16):
        time.sleep(0.1)
        if kw["cancel_cb"]():
            return {"cancelled": True}
    if STATE["mode"] == "dead":
        raise S.SensexBackfillError(B._dead_text("807"))
    bad = [{"expiry": "2025-09-02", "why": "still 0.80% of spot in time value at its last minute"}] if STATE["mode"] == "suspect" else []
    return {"underlying": "SENSEX", "spot": {"rows_upserted": 7500, "after_close_left_out": 0},
            "options": {"rows_upserted": 315000, "days_covered": 20, "expiries": ["2026-12-17", "2026-12-24"], "errors": [], "pieces_skipped_done": 0},
            "label_check": {"expiries": 2, "checked": 1, "suspect": bad}}


S.run_sensex_backfill = fake_run
_quiet = list(U.app.router.routes)
U.app.include_router(R.router)
U.app.router.routes[:] = [r for r in U.app.router.routes if r not in _quiet] + _quiet

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
SHOTS = os.environ.get("SHOTS") or (sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else "")
CHROME = os.environ.get("CHROME") or next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",) if os.path.exists(c)), None)
fails, N = [], [0]
CARD = "[data-testid=sensex-backfill-card]"


def check(tc, ok, name, note=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  — {str(note)[:400]}" if note and not ok else ""))
    if not ok:
        fails.append(tc)


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.locator(CARD).scroll_into_view_if_needed()
        pg.locator(CARD).screenshot(path=os.path.join(SHOTS, f"{name}.png"))


card = lambda pg: pg.locator(CARD)                                     # noqa: E731
start = lambda pg: pg.locator("[data-testid=sensex-start]")            # noqa: E731
has = lambda pg, rx: pg.wait_for_function("([sel, rx]) => new RegExp(rx).test(document.querySelector(sel).innerText)", arg=[CARD, rx], timeout=8000)   # noqa: E731
OVER = """sel => [...document.querySelectorAll(sel + ' *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1)
  .map(e => e.tagName + ' ' + e.textContent.slice(0, 40))"""
SMALL = """sel => [...document.querySelectorAll(sel + ' *')].filter(e => e.children.length === 0 && e.textContent.trim() && parseFloat(getComputedStyle(e).fontSize) < 11)
  .map(e => e.tagName + ' ' + e.textContent.slice(0, 40))"""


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
    pg.get_by_role("button", name="Backfill", exact=True).click(timeout=15000)
    card(pg).wait_for(timeout=10000)
    return pg


def run_once(pg, mode, wait_for):
    STATE["mode"] = mode
    start(pg).click()
    pg.locator(wait_for).wait_for(timeout=15000)


def main():
    from playwright.sync_api import sync_playwright
    U.start(PORT)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
            f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        pg = open_page(b, 1440, 1000, "dark")
        print("Before the start")
        text = card(pg).inner_text()
        frm = pg.locator("[data-testid=sensex-from]").input_value()
        below = pg.evaluate("() => document.querySelector('[data-testid=sensex-backfill-card]').getBoundingClientRect().top > document.querySelector('[data-testid=bnf-backfill-card]').getBoundingClientRect().bottom")
        check("TC-SNX-0025", "SENSEX BACKFILL" in text.upper() and "goes on where it stopped" in text and "Weekly options start on 15 May 2023" in text
              and "Monthly options trade too little" in text and start(pg).is_enabled() and frm == "2023-05-15"
              and pg.locator("[data-testid=sensex-to]").input_value() == str(date.today()) and below
              and card(pg).get_by_label("index").is_checked() and card(pg).get_by_label("weekly options").is_checked() and card(pg).get_by_label("monthly").count() == 0,
              "the Backfill tab has a Sensex card below the BankNifty one, with one button; it opens on 15 May 2023 to today, index and weekly options ticked, no monthly tick", (frm, below, text[:200]))
        pg.locator("[data-testid=sensex-plan]").wait_for()
        plan = pg.locator("[data-testid=sensex-plan]").inner_text()
        m = re.search(r"about ([\d,]+) requests and about ([\d.]+) GB, about ([\d.]+) hours \(an estimate\)\. Free on this disk: 2 GB\.$", plan)
        small = pg.locator("[data-testid=sensex-small-disk]").inner_text()
        check("TC-SNX-0026", bool(m) and int(m[1].replace(",", "")) > 20000 and float(m[2]) >= 0.5 and float(m[3]) > 3 and "Not enough room" in small and "1.5 GB is left" in small,
              "May 2023 to today on a disk with 2 GB free: the card gives requests, size and hours, and says the disk is too small", (plan, small))
        shot(pg, "sensex-card-too-small")
        STATE["free"] = 50.0
        pg.locator("[data-testid=sensex-from]").fill("2021-09-22")
        has(pg, "Free on this disk: 50 GB\\. Sensex weekly options exist")      # the line of the new dates, not the one before
        plan2 = pg.locator("[data-testid=sensex-plan]").inner_text()
        check("TC-SNX-0026", "Free on this disk: 50 GB. Sensex weekly options exist from 15 May 2023: before that day only the index is fetched." in plan2
              and pg.locator("[data-testid=sensex-small-disk]").count() == 0,
              "a From date before 15 May 2023: the card says weekly options start then; with room on the disk there is no warning", plan2)
        pg.locator("[data-testid=sensex-from]").fill("2026-12-01")
        pg.wait_for_function("() => !document.querySelector('[data-testid=sensex-plan]').innerText.includes('exist from')")
        has(pg, "requests and about under 0\\.1 GB, about \\d+ minutes")

        print("A run")
        STATE["mode"] = "ok"
        card(pg).get_by_label("index").uncheck()
        start(pg).click()
        has(pg, "^[^]*index · 2 of 4 requests")
        busy = card(pg).inner_text()
        has(pg, "weekly options · 30 of 84 requests · 1,23,456 candles")
        check("TC-SNX-0027", "Backfilling…" in busy and start(pg).is_disabled() and card(pg).get_by_role("button", name="Cancel").count() == 1,
              "while it runs the card shows what is being fetched and how far it is, with a Cancel button", busy[-300:])
        shot(pg, "sensex-card-running")
        pg.locator("[data-testid=sensex-done]").wait_for(timeout=15000)
        done = pg.locator("[data-testid=sensex-done]").inner_text()
        asked = STATE["asked"][-1]
        check("TC-SNX-0027", done == "Done · index 7,500 candles · weekly options 3,15,000 candles / 20 days / 2 expiries · expiry dates checked on 1 contract, all fit"
              and asked["do_spot"] is False and asked["do_weekly"] is True and "do_monthly" not in asked and str(asked["date_from"]) == "2026-12-01"
              and str(asked["db_path"]).endswith("SENSEX.db"),
              "at the end it says what was stored and that the expiry dates fit; the run got the dates and ticks of the card", (done, {k: str(v) for k, v in asked.items() if k.startswith(('do_', 'date'))}))
        shot(pg, "sensex-card-done")

        print("Things going wrong")
        run_once(pg, "suspect", "[data-testid=sensex-suspect]")
        sus = pg.locator("[data-testid=sensex-suspect]").inner_text()
        check("TC-SNX-0028", "1 expiry date may be named wrongly" in sus and "2 Sep 2025" in sus and "do not trust a backtest across it yet" in sus,
              "an expiry date that does not fit is named on the card, with the warning not to trust it", sus)
        shot(pg, "sensex-card-suspect")
        run_once(pg, "dead", "[data-testid=sensex-error]")
        err = pg.locator("[data-testid=sensex-error]").inner_text()
        check("TC-SNX-0028", "access token is invalid or has expired" in err and "Connections" in err and pg.locator("[data-testid=sensex-done]").count() == 0 and start(pg).is_enabled(),
              "an expired token is said in plain words, nothing is shown as done, and the button works again", err)
        shot(pg, "sensex-card-token")
        STATE["mode"] = "slow"
        start(pg).click()
        card(pg).get_by_role("button", name="Cancel").click()
        pg.locator("[data-testid=sensex-error]").wait_for(timeout=15000)
        err = pg.locator("[data-testid=sensex-error]").inner_text()
        check("TC-SNX-0029", "cancelled" in err and "kept" in err and start(pg).is_enabled(), "Cancel stops the run and says that what was downloaded is kept", err)
        STATE["free"] = 1.2
        STATE["mode"] = "ok"
        start(pg).click()
        has(pg, "Only 1\\.2 GB is free")
        err = pg.locator("[data-testid=sensex-error]").inner_text()
        check("TC-SNX-0029", "Only 1.2 GB is free" in err and "{" not in err, "with 1.2 GB free the start is refused in plain words, not as code", err)
        STATE["free"] = 50.0
        bnf = pg.locator("[data-testid=bnf-backfill-card]").inner_text()
        check("TC-SNX-0029", "Backfill BankNifty" in bnf and pg.locator("[data-testid=bnf-start]").is_enabled() and pg.locator("[data-testid=bnf-error]").count() == 0
              and pg.locator("[data-testid=bnf-done]").count() == 0 and pg.errors == [],
              "the BankNifty card beside it is untouched by all of this, and the page has no script error", (bnf[-200:], pg.errors))
        pg.context.close()

        STATE["creds"] = False
        pg = open_page(b, 1440, 1000, "dark")
        text = card(pg).inner_text()
        check("TC-SNX-0030", start(pg).is_disabled() and "Add your Dhan client id and access token on the Connections page first" in text,
              "without Dhan credentials the button is off and the card says where to add them", text[-200:])
        shot(pg, "sensex-card-no-dhan")
        pg.context.close()
        STATE["creds"] = True

        print("Widths and themes")
        for w, theme in ((1440, "light"), (1100, "dark"), (390, "dark")):
            pg = open_page(b, w, 900, theme)
            pg.locator("[data-testid=sensex-plan]").wait_for()
            over, small = pg.evaluate(OVER, CARD), pg.evaluate(SMALL, CARD)
            check("TC-SNX-0031", over == [] and small == [] and pg.errors == [],
                  f"{w} px, {theme}: the card stays inside the page, no letters under 11 px, no script error", (over[:5], small[:5], pg.errors))
            shot(pg, f"sensex-card-{w}-{theme}")
            # BACKFILL_OUTAGE_20261227 (TD-381): the longest progress line there is, at every width
            STATE["mode"] = "wait"
            start(pg).click()
            has(pg, "weekly options · 30 of 84 requests · 1,23,456 candles · 2026-12-21\\.\\.2026-12-22 · Dhan not reachable for 3 of 30 min: still trying")
            line = card(pg).inner_text()
            over, small = pg.evaluate(OVER, CARD), pg.evaluate(SMALL, CARD)
            check("TC-SNX-0033", over == [] and small == [] and "left" not in line.split("Dhan not reachable")[1][:60] and card(pg).get_by_role("button", name="Cancel").count() == 1,
                  f"{w} px, {theme}: while Dhan cannot be reached the card says so and for how long, in place of the time left; the line stays inside the page and Cancel is there",
                  (over[:5], small[:5], line[-200:]))
            shot(pg, f"sensex-card-waiting-{w}-{theme}")
            pg.locator("[data-testid=sensex-done]").wait_for(timeout=15000)
            STATE["mode"] = "ok"
            pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
    sys.exit(1 if fails else 0)


main()
