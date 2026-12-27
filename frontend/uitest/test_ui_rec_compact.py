"""
test_ui_rec_compact.py — REC_COMPACT_20261227 (TD-378): the recorder's own file as a row of the "Make history smaller"
card on Backtest → Backfill. Real browser, BUILT frontend, the REAL /api/backtest/compact routes and the real
rec_compact.make_smaller on a real (small) recorder file in a throw-away HOME. Like test_ui_compact_history.py it may
run while Scalp is open: the page is served on a port of its own.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_rec_compact.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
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
from app.recorder import rec_compact as RC                             # noqa: E402
from app.recorder import rec_db as RD                                  # noqa: E402
from app.recorder import rec_jobs as RJ                                # noqa: E402
from app.utils.app_paths import APP_HOME                               # noqa: E402

assert str(APP_HOME).startswith(U.TMP), APP_HOME
REC = RD.db_path()
assert str(REC).startswith(U.TMP), REC
REC.parent.mkdir(parents=True, exist_ok=True)
COLS = ", ".join(CS.COLS)
STATE = {"free": 12.0, "slow": 0.0, "open": True}
FILE = "recorder/NIFTY.db"
DAYS = 3
PER_DAY = 1200


def make(path):
    """A recorder file as every machine has it today: the usual table, three days of candles."""
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(str(path) + ext):
            os.remove(str(path) + ext)
    c = sqlite3.connect(str(path))
    c.executescript(RD._SCHEMA)
    day0 = 1_766_374_200                     # 22 Dec 2025 09:00 India time
    c.executemany(f"INSERT INTO backtest_candles_1m ({COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  [(100 + i % 4, day0 + d * 86400 + (i // 4) * 60, "NIFTY", f"NIFTY25D30{24000 + 50 * (i % 4)}CE", "CE", 24000.0 + 50 * (i % 4),
                    "2025-12-30", 100.05 + i, 101.0 + i, 99.5 + i, 100.5 + i, i, i * 3)
                   for d in range(DAYS) for i in range(PER_DAY)])
    c.commit()
    c.close()


def rows(path=REC):
    c = sqlite3.connect(str(path))
    try:
        return c.execute(f"SELECT {COLS} FROM backtest_candles_1m ORDER BY instrument_token, ts").fetchall()
    finally:
        c.close()


def kept():
    return sorted(p.name for p in RC.backup_folder().glob("NIFTY_before_smaller_format_*.db"))


make(REC)
BEFORE = rows()
CANDLES = DAYS * PER_DAY
CS.free_gb = lambda path: STATE["free"]
RJ.active = lambda: True                      # this machine records
RJ.busy = lambda: False
RC.quiet = lambda now=None: not STATE["open"]
_real_convert, _real_sums = CS.convert, RC.day_sums


def paced(path, progress_cb=None, cancel_cb=None, **k):
    def prog(p):
        progress_cb(p)
        time.sleep(STATE["slow"])
    return _real_convert(path, progress_cb=prog, cancel_cb=cancel_cb, **k)


def paced_sums(path, progress_cb=None):
    def prog(n):
        if progress_cb:
            progress_cb(n)
        time.sleep(STATE["slow"])
    return _real_sums(path, prog)


CS.convert = paced
RC.day_sums = paced_sums
CS.CHUNK = 600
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
ROW, BTN = f"[data-testid='compact-row-{FILE}']", f"[data-testid='compact-start-{FILE}']"
OVER = f"""() => [...document.querySelectorAll("{CARD} *")].filter(e => e.getBoundingClientRect().right > innerWidth + 1)
  .map(e => e.tagName + ' ' + e.textContent.slice(0, 40))"""


def check(tc, ok, name, note=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  — {str(note)[:500]}" if note and not ok else ""))
    if not ok:
        fails.append(tc)


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.locator(CARD).scroll_into_view_if_needed()
        pg.screenshot(path=os.path.join(SHOTS, f"{name}.png"), full_page=True)


def open_page(b, w, h, theme, level="admin"):
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata")
    pg = ctx.new_page()
    pg.set_default_timeout(8000)
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}');")
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level=level)))
    pg.route("**/api/app/settings", lambda r: r.fulfill(json={"theme": theme, "settings": {"pages": {"backtest": True}}, "pages": {"backtest": True}}))
    if level != "admin":                      # the app answers a standard licence 403 on every backtest route
        pg.route("**/api/backtest/**", lambda r: r.fulfill(status=403, json={"detail": "admins only"}))
    pg.goto("http://preview.test:47321/#/backtest")
    if level == "admin":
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
        pg = open_page(b, 1440, 1000, "dark")
        row = " ".join(pg.locator(ROW).inner_text().split())
        check("TC-CMP-0032", "Recorded days (recorder/NIFTY.db)" in row and f"{CANDLES:,} candles" in row and "would be about" in row,
              "the card lists the recorder's own file by a plain name, with its candles and the size it would have", row)
        check("TC-CMP-0032", pg.locator(BTN).is_disabled() and "The recorder is recording today. This can be done after the market closes at 15:45." in row,
              "while the market is open the button is off and the row says when it can be done", row)
        shot(pg, "rec-compact-market-open")
        pg.context.close()
        STATE["open"], STATE["free"] = False, 0.0
        pg = open_page(b, 1440, 1000, "dark")
        row = " ".join(pg.locator(ROW).inner_text().split())
        check("TC-CMP-0032", pg.locator(BTN).is_disabled() and "GB free while it runs; 0 GB is free" in row and "A copy of the file as it is now is kept first" in row,
              "with too little free disk the button is off, and the row gives both figures and says a copy is kept first", row)
        pg.context.close()
        STATE["free"] = 12.0
        pg = open_page(b, 1440, 1000, "dark")
        row = " ".join(pg.locator(ROW).inner_text().split())
        check("TC-CMP-0032", pg.locator(BTN).is_enabled() and "The recorder does this by itself after the market closes; the button does it now." in row
              and f"kept first, in {RC.backup_folder()}" in row and "{" not in row,
              "after the close the button works, and the row says the recorder does it by itself and where the copy goes", row)
        shot(pg, "rec-compact-ready")

        print("A run")
        pg.locator(BTN).click()
        asked = pg.locator(ROW).inner_text()
        check("TC-CMP-0033", "Start now?" in asked and rows() == BEFORE and not R._COMPACT["running"] and kept() == [], "the first press only asks; nothing has started and no copy is made yet", asked)
        STATE["slow"] = 0.3
        pg.locator("[data-testid=compact-yes]").click()
        pg.wait_for_function(f"() => /step [12] of 6/.test(document.querySelector(\"{CARD}\").innerText)", timeout=10000)
        busy = pg.locator(CARD).inner_text()
        check("TC-CMP-0033", "Recorded days (recorder/NIFTY.db) · step " in busy and " of 6 · " in busy and pg.locator("[data-testid=compact-cancel]").count() == 1,
              "while it runs the card names the file and which of the six steps it is on, and shows Stop", busy[-300:])
        shot(pg, "rec-compact-running")
        pg.wait_for_function(f"() => /step [3456] of 6/.test(document.querySelector(\"{CARD}\").innerText)", timeout=30000)
        STATE["slow"] = 0.0
        pg.locator("[data-testid=compact-done]").wait_for(timeout=30000)
        done = " ".join(pg.locator("[data-testid=compact-done]").inner_text().split())
        pg.wait_for_function(f"() => /already in the smaller format/.test(document.querySelector(\"{ROW}\").innerText)", timeout=8000)
        row = " ".join(pg.locator(ROW).inner_text().split())
        copies = kept()
        check("TC-CMP-0033", f"all {CANDLES:,} candles checked identical" in done and f"All {DAYS} recorded days add up to the copy of the file as it was" in done
              and len(copies) == 1 and copies[0] in done, "the end says every candle was checked, that all the recorded days match the copy, and where the copy is", (done, copies))
        check("TC-CMP-0033", pg.locator(BTN).count() == 0 and rows() == BEFORE and CS.size_report(str(REC))["format"] == "compact"
              and len(copies) == 1 and rows(RC.backup_folder() / copies[0]) == BEFORE,
              "the file is in the smaller format with the same candles, and the kept copy holds them too")
        check("TC-CMP-0033", "already in the smaller format" in row and f"all {DAYS} recorded days were checked against a copy of the file as it was" in row and copies[0] in row,
              "the row then says when it was changed, that the days were checked, and where the copy is", row)
        shot(pg, "rec-compact-done")
        check("TC-CMP-0033", not pg.errors, "the page raised no script error", pg.errors[:2])
        pg.context.close()

        print("Stop")
        for f in RC.backup_folder().glob("NIFTY_before_smaller_format_*.db"):
            f.unlink()
        make(REC)
        R._COMPACT.update(result=None, error=None, file=None, progress=None)
        STATE["slow"] = 0.5
        pg = open_page(b, 1440, 1000, "dark")
        pg.locator(BTN).click()
        pg.locator("[data-testid=compact-yes]").click()
        pg.locator("[data-testid=compact-cancel]").click()
        pg.locator("[data-testid=compact-error]").wait_for(timeout=30000)
        STATE["slow"] = 0.0
        err = pg.locator("[data-testid=compact-error]").inner_text()
        check("TC-CMP-0034", err == "Stopped. The file is exactly as it was." and rows() == BEFORE and CS.size_report(str(REC))["format"] == "usual"
              and kept() == [] and pg.locator(BTN).is_enabled(),
              "Stop ends the run, the file is as it was, the copy made for this run is removed again, and the button is back", (err, kept()))
        pg.context.close()

        print("Widths, themes, standard user")
        for w, h, theme in ((1440, 1000, "light"), (1100, 720, "dark"), (390, 844, "dark")):
            pg = open_page(b, w, h, theme)
            over = pg.evaluate(OVER)
            check("TC-CMP-0035", not over and not pg.errors and pg.locator(BTN).is_visible(), f"at {w} px ({theme}) the recorder's row fits the page and its button shows", over[:3])
            shot(pg, f"rec-compact-{w}-{theme}")
            pg.context.close()
        STATE["open"] = True
        pg = open_page(b, 390, 844, "light")
        over = pg.evaluate(OVER)
        check("TC-CMP-0035", not over and pg.locator(BTN).is_disabled(), "at 390 px the longer wait sentence fits the page too", over[:3])
        shot(pg, "rec-compact-390-wait")
        pg.context.close()
        pg = open_page(b, 1440, 900, "dark", level="user")
        pg.wait_for_timeout(2500)
        check("TC-CMP-0035", pg.errors == [] and pg.locator(CARD).count() == 0 and pg.get_by_role("button", name="Backfill", exact=True).count() == 0,
              "a standard user sees neither the Backfill tab nor the card", pg.errors)
        shot_std = os.path.join(SHOTS, "rec-compact-standard-user.png") if SHOTS else None
        if shot_std:
            pg.screenshot(path=shot_std, full_page=True)
        pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
