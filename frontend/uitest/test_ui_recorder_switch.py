"""
test_ui_recorder_switch.py — REC_SWITCH_20261226 (TD-369): the recording check, the ON / OFF switch and the missed-days
line on Backtest → Backfill. Real browser, BUILT frontend; the recorder's answers are fixed here, so no Kite, no Telegram
and no recorder file is needed. Like test_ui_bnf_backfill.py it may run while Scalp is open: the page is served on a port
of its own.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_recorder_switch.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
SHOTS = os.environ.get("SHOTS") or (sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else "")
CHROME = os.environ.get("CHROME") or next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",) if os.path.exists(c)), None)
fails, N = [], [0]
NOW = int(time.time())
BASE = {"on": True, "admin": True, "switch": "default", "state": "ok", "code": "live", "day": None, "at": NOW - 600, "why": None, "note": None,
        "missed": [], "alert": None, "days_back": 14, "supervised": False}
STATE = {"health": dict(BASE), "posts": [], "gate": 200}
DAYS = [{"day": "2026-12-24", "band_n": 280, "pulled_n": 280, "lost_n": 0, "error_n": 0, "bars": 105000, "spot_bars": 375, "completeness": 1.0, "quality": "clean",
         "last_pull_at": NOW - 600, "final_at": NOW - 600, "attempts": 1, "notes": None}]
OVER = """() => [...document.querySelectorAll('[data-testid=rec-check], [data-testid=rec-check] *, [data-testid=rec-missed], [data-testid=rec-index]')]
  .filter(e => e.getBoundingClientRect().right > innerWidth + 1).map(e => e.tagName + ' ' + e.textContent.slice(0, 40))"""


def check(tc, ok, name, note=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  — {str(note)[:500]}" if note and not ok else ""))
    if not ok:
        fails.append(tc)


def status():
    return {"ok": True, "db_path": "~/.scalp-app/backtest/recorder/NIFTY.db", "exists": True, "cutover": "2026-09-01", "busy": False, "last_pass": None,
            "last_error": None, "backup_dir": "~/iCloud/ScalpRecorder", "backup_off_machine": True, "keep": 7, "enabled": STATE["health"]["on"], "days": DAYS,
            "health": STATE["health"], "size_mb": 1270.0,
            "index": {"why": None, "files": {"SENSEX": {"say": "Sensex", "day": DAYS[0]["day"], "quality": "clean", "at": NOW, "open": False, "missed": [{"day": "2026-12-17", "why": "partial"}]},     # ── INDEX_RECORDER_20261229 ──
                                             "BANKNIFTY": {"say": "BankNifty", "day": None, "quality": None, "at": None, "open": False, "missed": []}}}}


def on_settings(route):
    body = json.loads(route.request.post_data or "{}")
    STATE["posts"].append(body)
    if STATE["gate"] != 200:
        return route.fulfill(status=STATE["gate"], json={"detail": "this install sets recording itself (SCALP_RECORDER), so the switch cannot change it"})
    if "enabled" in body:
        STATE["health"] = dict(BASE, on=True) if body["enabled"] else dict(BASE, on=False, state="off", code="off", switch="setting", at=None)
        if body["enabled"]:
            STATE["health"]["switch"] = "setting"
    route.fulfill(json={"ok": True, "settings": body, "health": STATE["health"]})


def open_page(b, w, h, theme, level="admin"):
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata")
    pg = ctx.new_page()
    pg.set_default_timeout(8000)
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}');")
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level=level)))
    pg.route("**/api/app/settings", lambda r: r.fulfill(json={"theme": theme, "settings": {"pages": {"backtest": True}}, "pages": {"backtest": True}}))
    pg.route("**/api/recorder/status*", lambda r: r.fulfill(json=status()) if level == "admin" else r.fulfill(status=403, json={"detail": "admins only"}))
    pg.route("**/api/recorder/seam*", lambda r: r.fulfill(json={"ok": True, "last": None}))
    pg.route("**/api/recorder/settings", on_settings)
    pg.goto("http://preview.test:47321/#/backtest")
    return pg


def backfill(pg):
    pg.get_by_role("button", name="Backfill", exact=True).click(timeout=15000)
    pg.locator("[data-testid=rec-check]").wait_for(timeout=15000)


def line(pg):
    return " ".join(pg.locator("[data-testid=rec-line]").inner_text().split())


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.locator("[data-testid=rec-check]").scroll_into_view_if_needed()
        pg.screenshot(path=os.path.join(SHOTS, f"{name}.png"), full_page=True)


def main():
    from playwright.sync_api import sync_playwright
    U.start(PORT)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
            f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        print("The check and the switch")
        pg = open_page(b, 1440, 1000, "dark")
        backfill(pg)
        sw = pg.get_by_role("group", name="Recording")
        check("TC-REC-0202", line(pg).startswith("Recording. Today's candles were last stored at ") and pg.locator("[data-testid=rec-check]").get_attribute("data-state") == "ok"
              and sw.locator("button[aria-pressed=true]").inner_text() == "On" and pg.locator("[data-testid=rec-missed]").count() == 0,
              "the recorder card says in one line that it records, with the switch on On and no missed day", line(pg))
        shot(pg, "rec-on-1440-dark")
        ix = pg.locator("[data-testid=rec-index]").inner_text()               # ── INDEX_RECORDER_20261229 ──
        check("TC-REC-0254", ix.startswith("Sensex and BankNifty are fetched every trading day from 15:50. Sensex: ") and " is recorded whole. BankNifty: nothing is recorded yet. Sensex is not whole for " in ix and "a backtest needs a download for that day." in ix,
              "the card says what was last recorded of Sensex and BankNifty", ix)
        sw.get_by_role("button", name="Off").click()
        ask = pg.locator("[data-testid=ask]")
        ask.wait_for()
        q = " ".join(ask.inner_text().split())
        pg.locator("[data-testid=ask-cancel]").click()
        check("TC-REC-0203", "Switch recording off?" in q and "only in part" in q and "Keep it on" in q and STATE["posts"] == []
              and sw.locator("button[aria-pressed=true]").inner_text() == "On",
              "Off asks first and says what is lost; 'Keep it on' changes nothing", (q, STATE["posts"]))
        shot(pg, "rec-ask-1440-dark")
        sw.get_by_role("button", name="Off").click()
        pg.locator("[data-testid=ask-off]").click()
        pg.wait_for_function("() => /Recording is off\\. No market data/.test(document.querySelector('[data-testid=rec-line]').innerText)")
        check("TC-REC-0203", STATE["posts"] == [{"enabled": False}] and sw.locator("button[aria-pressed=true]").inner_text() == "Off"
              and pg.locator("[data-testid=rec-check]").get_attribute("data-state") == "off",
              "'Switch it off' tells the app once; the line and the switch then say off", (STATE["posts"], line(pg)))
        shot(pg, "rec-off-1440-dark")
        sw.get_by_role("button", name="On").click()
        pg.wait_for_function("() => /^Recording\\./.test(document.querySelector('[data-testid=rec-line]').innerText)")
        check("TC-REC-0203", STATE["posts"] == [{"enabled": False}, {"enabled": True}] and pg.locator("[data-testid=ask]").count() == 0,
              "On needs no question and tells the app once", STATE["posts"])
        STATE["gate"] = 409
        sw.get_by_role("button", name="Off").click()
        pg.locator("[data-testid=ask-off]").click()
        pg.get_by_text("Not changed: this install sets recording itself").wait_for()
        check("TC-REC-0203", sw.locator("button[aria-pressed=true]").inner_text() == "On", "a switch the app refuses is said in words and stays where it was", line(pg))
        STATE["gate"] = 200
        pg.context.close()

        print("Trouble and missed days")
        STATE["health"] = dict(BASE, state="trouble", code="error", why="login", at=None, day="2026-12-28",
                               missed=[{"day": "2026-12-23", "why": "partial"}, {"day": "2026-12-24", "why": "open"}], alert={"at": NOW - 3600, "sent": True})
        pg = open_page(b, 1440, 1000, "dark")
        backfill(pg)
        miss = " ".join(pg.locator("[data-testid=rec-missed]").inner_text().split())
        check("TC-REC-0204", line(pg) == "Not recording: there is no Zerodha login. Nothing is stored for today yet. Log in to Zerodha on Connections; the app then stores the day by itself."
              and pg.locator("[data-testid=rec-check]").get_attribute("data-state") == "trouble"
              and "Not recorded whole in the last 14 days:" in miss and "(only in part)" in miss and "(not recorded)" in miss and "A Telegram message was sent to you (" in miss,
              "when it does not record the line gives the reason and what to do, and the missed days are named with the Telegram message", (line(pg), miss))
        shot(pg, "rec-trouble-1440-dark")
        pg.context.close()
        STATE["health"] = dict(BASE, on=False, state="off", code="off", switch="install", at=None)
        pg = open_page(b, 1440, 1000, "dark")
        backfill(pg)
        check("TC-REC-0204", "This install sets it itself" in line(pg) and pg.get_by_role("group", name="Recording").count() == 0,
              "when the install decides, the card says so and shows no switch", line(pg))
        pg.context.close()

        print("Widths, themes, standard user")
        STATE["health"] = dict(BASE, state="trouble", code="error", why="login", at=None, day="2026-12-28",
                               missed=[{"day": "2026-12-23", "why": "partial"}, {"day": "2026-12-24", "why": "open"}], alert={"at": NOW - 3600, "sent": False})
        for w, theme in ((1440, "light"), (1100, "dark"), (390, "dark")):
            pg = open_page(b, w, 900, theme)
            backfill(pg)
            over = pg.evaluate(OVER)
            check("TC-REC-0205", over == [] and pg.errors == [] and pg.get_by_role("group", name="Recording").is_visible(),
                  f"{w} px, {theme}: the check, the switch and the missed days stay inside the page, no script error", (over[:4], pg.errors))
            shot(pg, f"rec-trouble-{w}-{theme}")
            pg.context.close()
        pg = open_page(b, 1440, 900, "dark", level="user")
        pg.wait_for_timeout(2500)
        check("TC-REC-0205", pg.errors == [] and pg.locator("[data-testid=rec-check]").count() == 0 and pg.get_by_role("button", name="Backfill", exact=True).count() == 0,
              "a standard user sees neither the Backfill tab nor the recorder's check and switch", pg.errors)
        pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
    sys.exit(1 if fails else 0)


main()
