"""
test_ui_bnf_backfill.py — BNF_BACKFILL_20261225 (TD-354): the BankNifty card on Backtest → Backfill. Real browser, BUILT
frontend, the REAL /api/backtest routes; Dhan and the download itself are fakes (no network, no token). Like test_ui_fib.py
it may run while Scalp is open: the page is served on a port of its own.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_bnf_backfill.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
"""
import os
import re
import socket
import sys
import time
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
import app.api.backtest_routes as R                                    # noqa: E402
import app.backtest.dhan.banknifty_backfill as B                       # noqa: E402
from app.utils.app_paths import APP_HOME                               # noqa: E402

assert str(APP_HOME).startswith(U.TMP), APP_HOME
(APP_HOME / "backtest").mkdir(parents=True, exist_ok=True)
STATE = {"creds": True, "free": 3.2, "mode": "ok", "asked": []}
R._load_dhan_creds = lambda: {"client_id": "1100000000", "access_token": "t"} if STATE["creds"] else None
B.free_gb = lambda path: STATE["free"]


def fake_run(**kw):
    STATE["asked"].append(kw)
    kw["progress_cb"]({"phase": "spot", "done": 2, "planned": 4, "rows": 1500, "chunk": "2026-12-01..2026-12-14"})
    time.sleep(1.6)
    kw["progress_cb"]({"phase": "options", "done": 30, "planned": 84, "rows": 123456, "chunk": "2026-11-21..2026-12-15", "series": "monthly"})
    for _ in range(40 if STATE["mode"] == "slow" else 16):
        time.sleep(0.1)
        if kw["cancel_cb"]():
            return {"cancelled": True}
    if STATE["mode"] == "dead":
        raise B.BankNiftyBackfillError(B._dead_text("807"))
    bad = [{"expiry": "2024-03-27", "why": "still 0.80% of spot in time value at its last minute"}] if STATE["mode"] == "suspect" else []
    return {"underlying": "BANKNIFTY", "spot": {"rows_upserted": 7500},
            "options": {"rows_upserted": 315000, "days_covered": 20, "expiries": ["2026-11-24", "2026-12-29"], "errors": [], "pieces_skipped_done": 0},
            "label_check": {"expiries": 2, "checked": 1, "suspect": bad}}


B.run_banknifty_backfill = fake_run
_quiet = list(U.app.router.routes)
U.app.include_router(R.router)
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


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.locator("[data-testid=bnf-backfill-card]").scroll_into_view_if_needed()
        pg.screenshot(path=os.path.join(SHOTS, f"{name}.png"), full_page=True)


card = lambda pg: pg.locator("[data-testid=bnf-backfill-card]")        # noqa: E731
start = lambda pg: pg.locator("[data-testid=bnf-start]")               # noqa: E731
OVER = """() => [...document.querySelectorAll('[data-testid=bnf-backfill-card] *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1)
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
        frm = pg.locator("[data-testid=bnf-from]").input_value()
        check("TC-BNF-0026", "BANKNIFTY BACKFILL" in text.upper() and "goes on where it stopped" in text and start(pg).is_enabled()
              and abs((date.today() - date.fromisoformat(frm)).days - 5 * 365) <= 3,
              "the Backfill tab has a BankNifty card with one button; it opens on the last five years", (frm, text[:200]))
        pg.locator("[data-testid=bnf-plan]").wait_for()
        plan = pg.locator("[data-testid=bnf-plan]").inner_text()
        m = re.search(r"about ([\d,]+) requests and about ([\d.]+) GB\b.*Free on this disk: 3\.2 GB", plan)   # "… GB, about 9.4 hours (an estimate). Free …"
        # ── BNF_UITEST_GB_20261227 ── (DEF-330) no fixed size: the smaller history format made five years about 2 GB. Too small
        # means what the card decides: the estimate leaves less than the 1.5 GB floor of the 3.2 GB that are free.
        check("TC-BNF-0027", bool(m) and int(m[1].replace(",", "")) > 4000 and 0 < STATE["free"] - float(m[2]) < B.MIN_FREE_GB and "not enough room" in plan and "1.5 GB is left" in plan,
              "five years on a disk with 3.2 GB free: the card gives requests and size, and says the disk is too small", plan)
        shot(pg, "bnf-card-too-small")
        pg.locator("[data-testid=bnf-from]").fill(str(date.today() - timedelta(days=30)))
        pg.wait_for_function("() => !document.querySelector('[data-testid=bnf-plan]').innerText.includes('not enough room')")
        plan2 = pg.locator("[data-testid=bnf-plan]").inner_text()
        check("TC-BNF-0027", "not enough room" not in plan2 and "Free on this disk: 3.2 GB" in plan2, "one month fits: the same line without the warning", plan2)

        print("A run")
        STATE["mode"] = "ok"
        card(pg).get_by_label("weekly").uncheck()
        start(pg).click()
        pg.wait_for_function("() => /spot · 2 of 4 requests/.test(document.querySelector('[data-testid=bnf-backfill-card]').innerText)", timeout=8000)
        busy = card(pg).inner_text()
        pg.wait_for_function("() => /monthly options · 30 of 84 requests · 1,23,456 candles/.test(document.querySelector('[data-testid=bnf-backfill-card]').innerText)", timeout=8000)
        check("TC-BNF-0028", "Backfilling…" in busy and start(pg).is_disabled() and card(pg).get_by_role("button", name="Cancel").count() == 1,
              "while it runs the card shows what is being fetched and how far it is, with a Cancel button", busy[-300:])
        shot(pg, "bnf-card-running")
        pg.locator("[data-testid=bnf-done]").wait_for(timeout=15000)
        done = pg.locator("[data-testid=bnf-done]").inner_text()
        asked = STATE["asked"][-1]
        check("TC-BNF-0028", "spot 7,500 candles" in done and "options 3,15,000 candles / 20 days / 2 expiries" in done and "expiry dates checked on 1 contracts, all fit" in done
              and asked["do_weekly"] is False and asked["do_monthly"] is True and str(asked["date_from"]) == str(date.today() - timedelta(days=30)),
              "at the end it says what was stored and that the expiry dates fit; the run got the dates and ticks of the card", (done, {k: str(v) for k, v in asked.items() if k.startswith(('do_', 'date'))}))
        shot(pg, "bnf-card-done")

        print("Things going wrong")
        run_once(pg, "suspect", "[data-testid=bnf-suspect]")
        sus = pg.locator("[data-testid=bnf-suspect]").inner_text()
        check("TC-BNF-0029", "1 expiry date may be named wrongly" in sus and "2024-03-27" in sus and "do not trust a backtest across it yet" in sus,
              "an expiry date that does not fit is named on the card, with the warning not to trust it", sus)
        run_once(pg, "dead", "[data-testid=bnf-error]")
        err = pg.locator("[data-testid=bnf-error]").inner_text()
        check("TC-BNF-0029", "access token is invalid or has expired" in err and "Connections" in err and pg.locator("[data-testid=bnf-done]").count() == 0 and start(pg).is_enabled(),
              "an expired token is said in plain words, nothing is shown as done, and the button works again", err)
        shot(pg, "bnf-card-token")
        STATE["mode"] = "slow"
        start(pg).click()
        card(pg).get_by_role("button", name="Cancel").click()
        pg.locator("[data-testid=bnf-error]").wait_for(timeout=15000)
        err = pg.locator("[data-testid=bnf-error]").inner_text()
        check("TC-BNF-0030", "cancelled" in err and "kept" in err and start(pg).is_enabled(), "Cancel stops the run and says that what was downloaded is kept", err)
        STATE["free"] = 1.2
        STATE["mode"] = "ok"
        start(pg).click()
        pg.wait_for_function("() => /Only 1\\.2 GB is free/.test(document.querySelector('[data-testid=bnf-backfill-card]').innerText)", timeout=8000)
        err = pg.locator("[data-testid=bnf-error]").inner_text()
        check("TC-BNF-0030", err.startswith("Only 1.2 GB is free") and "{" not in err, "with 1.2 GB free the start is refused in plain words, not as code", err)
        STATE["free"] = 3.2
        pg.context.close()

        STATE["creds"] = False
        pg = open_page(b, 1440, 1000, "dark")
        text = card(pg).inner_text()
        check("TC-BNF-0031", start(pg).is_disabled() and "Add your Dhan client id and access token on the Connections page first" in text,
              "without Dhan credentials the button is off and the card says where to add them", text[-200:])
        pg.context.close()
        STATE["creds"] = True

        print("Widths and themes")
        for w, theme in ((1440, "light"), (1100, "dark"), (390, "dark")):
            pg = open_page(b, w, 900, theme)
            pg.locator("[data-testid=bnf-plan]").wait_for()
            over = pg.evaluate(OVER)
            check("TC-BNF-0032", over == [] and pg.errors == [], f"{w} px, {theme}: the card stays inside the page, no script error", (over[:5], pg.errors))
            shot(pg, f"bnf-card-{w}-{theme}")
            pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
    sys.exit(1 if fails else 0)


main()
