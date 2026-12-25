"""
test_ui_compact_history.py — COMPACT_CANDLES_20261225: the "Make history smaller" card on Backtest → Backfill. Real browser,
BUILT frontend, the REAL /api/backtest/compact routes on real (small) history files in a throw-away HOME. Like
test_ui_bnf_backfill.py it may run while Scalp is open: the page is served on a port of its own.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_compact_history.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
"""
import os
import socket
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
import app.api.backtest_routes as R                                    # noqa: E402
from app.backtest.util import compact_store as CS                      # noqa: E402
from app.backtest.repo import backtest_repo as REPO                    # noqa: E402
from app.utils.app_paths import APP_HOME                               # noqa: E402

assert str(APP_HOME).startswith(U.TMP), APP_HOME
BASE = APP_HOME / "backtest"
(BASE / "corpus").mkdir(parents=True, exist_ok=True)
COLS = ", ".join(CS.COLS)
STATE = {"free": 12.0, "slow": 0.0}
MAIN, STOCK = str(BASE / "backtest.db"), str(BASE / "corpus" / "RELIANCE.db")


def make(path, n, token):
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(path + ext):
            os.remove(path + ext)
    c = sqlite3.connect(path)
    c.executescript(REPO._schema_sql())
    c.executemany(f"INSERT INTO backtest_candles_1m ({COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  [(token, 1_700_000_000 + i * 60, "NIFTY", "NIFTY23N1619500CE", "CE", 19500.0, "2023-11-16", 100.05 + i, 101.0 + i, 99.5 + i, 100.5 + i, i, i)
                   for i in range(n)])
    c.commit()
    c.close()


def rows(path):
    c = sqlite3.connect(path)
    try:
        return c.execute(f"SELECT {COLS} FROM backtest_candles_1m ORDER BY instrument_token, ts").fetchall()
    finally:
        c.close()


make(MAIN, 4000, 1)
make(STOCK, 600, 2)
BEFORE = rows(MAIN)
CS.free_gb = lambda path: STATE["free"]
_real_convert = CS.convert


def paced(path, progress_cb=None, cancel_cb=None, **k):
    def prog(p):
        progress_cb(p)
        time.sleep(STATE["slow"])
    return _real_convert(path, progress_cb=prog, cancel_cb=cancel_cb, **k)


CS.convert = paced
CS.CHUNK = 500
_quiet = list(U.app.router.routes)
U.app.include_router(R.router)
U.app.router.routes[:] = [r for r in U.app.router.routes if r not in _quiet] + _quiet

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
SHOTS = os.environ.get("SHOTS") or (sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else "")
CHROME = os.environ.get("CHROME") or next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",) if os.path.exists(c)), None)
fails, N = [], [0]
CARD = "[data-testid=compact-card]"
ROW_MAIN, ROW_STOCK = "[data-testid='compact-row-backtest.db']", "[data-testid='compact-row-corpus/RELIANCE.db']"
BTN_MAIN, BTN_STOCK = "[data-testid='compact-start-backtest.db']", "[data-testid='compact-start-corpus/RELIANCE.db']"
OVER = f"""() => [...document.querySelectorAll("{CARD} *")].filter(e => e.getBoundingClientRect().right > innerWidth + 1)
  .map(e => e.tagName + ' ' + e.textContent.slice(0, 40))"""


def check(tc, ok, name, note=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  — {str(note)[:400]}" if note and not ok else ""))
    if not ok:
        fails.append(tc)


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.locator(CARD).scroll_into_view_if_needed()
        pg.screenshot(path=os.path.join(SHOTS, f"{name}.png"), full_page=True)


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
    pg.locator(CARD).wait_for(timeout=10000)
    return pg


def main():
    from playwright.sync_api import sync_playwright
    U.start(PORT)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
            f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        print("Before the start")
        STATE["free"] = 0.4
        pg = open_page(b, 1440, 1000, "dark")
        text = pg.locator(CARD).inner_text()
        check("TC-CMP-0023", "MAKE HISTORY SMALLER" in text.upper() and "checked value for value" in text and "Main history (backtest.db)" in text and "RELIANCE" in text
              and "4,000 candles" in text and "600 candles" in text, "the Backfill tab has a card that lists the main history and each stock file with its candles", text[:400])
        row = pg.locator(ROW_MAIN).inner_text()
        check("TC-CMP-0023", pg.locator(BTN_MAIN).is_disabled() and "GB free while it runs; 0.4 GB is free" in row,
              "with too little free disk the button is off and the row gives both figures", row)
        shot(pg, "compact-card-no-room")
        pg.context.close()
        STATE["free"] = 12.0
        pg = open_page(b, 1440, 1000, "dark")
        check("TC-CMP-0023", pg.locator(BTN_MAIN).is_enabled() and pg.locator(BTN_STOCK).is_enabled(), "with room, each file has a working button")

        print("A run")
        pg.locator(BTN_MAIN).click()
        asked = pg.locator(ROW_MAIN).inner_text()
        check("TC-CMP-0024", "Start now?" in asked and rows(MAIN) == BEFORE and not R._COMPACT["running"], "the first press only asks; nothing has started", asked)
        pg.locator(ROW_MAIN).get_by_role("button", name="No").click()
        check("TC-CMP-0024", pg.locator(BTN_MAIN).is_enabled() and "Start now?" not in pg.locator(ROW_MAIN).inner_text(), "No puts the button back")
        STATE["slow"] = 0.25
        pg.locator(BTN_MAIN).click()
        pg.locator("[data-testid=compact-yes]").click()
        pg.wait_for_function(f"() => /step 1 of 4 · copying/.test(document.querySelector(\"{CARD}\").innerText)", timeout=8000)
        busy = pg.locator(CARD).inner_text()
        check("TC-CMP-0024", "Main history (backtest.db) · step 1 of 4" in busy and "of 4,000 candles" in busy and pg.locator("[data-testid=compact-cancel]").count() == 1
              and pg.locator(BTN_STOCK).is_disabled(), "while it runs the card names the step and how far it is, shows Stop, and the other file must wait", busy[-300:])
        shot(pg, "compact-card-running")
        pg.wait_for_function(f"() => /step 2 of 4 · checking/.test(document.querySelector(\"{CARD}\").innerText)", timeout=15000)
        STATE["slow"] = 0.0
        pg.locator("[data-testid=compact-done]").wait_for(timeout=20000)
        done = pg.locator("[data-testid=compact-done]").inner_text()
        pg.wait_for_function(f"() => /already in the smaller format/.test(document.querySelector(\"{ROW_MAIN}\").innerText)", timeout=8000)
        check("TC-CMP-0024", "all 4,000 candles checked identical" in done and pg.locator(BTN_MAIN).count() == 0 and rows(MAIN) == BEFORE and CS.size_report(MAIN)["format"] == "compact",
              "at the end it says every candle was checked identical, the row says the file is smaller, and the file really holds the same candles", done)
        shot(pg, "compact-card-done")

        print("Stop and refusals")
        stock_before = rows(STOCK)
        STATE["slow"] = 0.4
        pg.locator(BTN_STOCK).click()
        pg.locator("[data-testid=compact-yes]").click()
        pg.locator("[data-testid=compact-cancel]").click()
        pg.locator("[data-testid=compact-error]").wait_for(timeout=15000)
        STATE["slow"] = 0.0
        err = pg.locator("[data-testid=compact-error]").inner_text()
        check("TC-CMP-0025", err == "Stopped. The file is exactly as it was." and rows(STOCK) == stock_before and CS.size_report(STOCK)["format"] == "usual"
              and pg.locator(BTN_STOCK).is_enabled(), "Stop ends the run, says the file is as it was, and it is", err)
        R._JOBS.run["running"] = True
        pg.locator(BTN_STOCK).click()
        pg.locator("[data-testid=compact-yes]").click()
        pg.wait_for_function(f"() => /Wait until a backtest has finished/.test(document.querySelector(\"{CARD}\").innerText)", timeout=8000)
        err = pg.locator("[data-testid=compact-error]").inner_text()
        R._JOBS.run["running"] = False
        check("TC-CMP-0025", err.startswith("Wait until a backtest has finished") and "{" not in err and rows(STOCK) == stock_before,
              "while a backtest runs the start is refused in plain words, not as code", err)
        check("TC-CMP-0025", not pg.errors, "the page raised no script error", pg.errors[:2])
        pg.context.close()

        print("Widths and themes")
        for w, h, theme in ((1440, 1000, "light"), (1024, 900, "dark"), (760, 900, "light")):
            pg = open_page(b, w, h, theme)
            over = pg.evaluate(OVER)
            check("TC-CMP-0026", not over and not pg.errors and pg.locator(BTN_STOCK).is_visible(), f"at {w} px ({theme}) the card fits the page and its button shows", over[:3])
            shot(pg, f"compact-card-{w}-{theme}")
            pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
