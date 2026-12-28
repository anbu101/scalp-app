"""
test_ui_stop_trading.py — ACCOUNT_GUARD_20261224 (TD-338, TD-339): the Stop button, its dialog, the line that
says what is on, and the account loss limit in Settings. Real browser, BUILT frontend, and the REAL guard
module and routes behind it (app/risk/account_guard.py on a throw-away HOME); only the strategies' KILL is
faked. Like test_ui_car.py it serves the page on a port of its own, so it may run while Scalp is open.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_stop_trading.py [--shots FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import socket
import sys
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
from calm_fixture import INDICES, MARKET, METERS                       # noqa: E402
from dash_fixture import FLEET                                         # noqa: E402
from app.api import account_guard_routes, telegram_api                 # noqa: E402
from app.execution import broker_truth, kill_switch as KS              # noqa: E402
from app.risk import account_guard as AG                               # noqa: E402
from app.utils import market_hours as MH                               # noqa: E402

MH._now_ist = lambda: datetime(2026, 11, 17, 11, 42, tzinfo=timezone(timedelta(hours=5, minutes=30)))
telegram_api.notify_critical = lambda d: None
U.app.router.routes[0:0] = account_guard_routes.router.routes          # before the "quiet answer" catch-all
LEG = lambda sym, side, qty=195: {"symbol": sym, "side": side, "qty": qty}
IC = [LEG("NIFTY26N1725300CE", "SELL"), LEG("NIFTY26N1724950PE", "SELL"), LEG("NIFTY26N1726250CE", "BUY"), LEG("NIFTY26N1724050PE", "BUY")]
TARGETS = [
    {"id": "IC_V2", "can_close": True, "known": True, "pnl": -12350.0, "legs": IC},
    {"id": "TMA_V2", "can_close": True, "known": True, "pnl": 4210.0, "legs": [LEG("NIFTY26N1725050CE", "SELL", 65), LEG("NIFTY26N1726100CE", "BUY", 65)]},
    {"id": "TSG_V1", "can_close": True, "known": True, "pnl": None, "legs": [LEG("NIFTY26N1725300CE", "SELL", 130)]},
    {"id": "VET_V1", "can_close": True, "known": True, "pnl": 0.0, "legs": []}]
KILLS, GO = [], threading.Event()


def kill(sid):
    KILLS.append(sid)
    GO.wait(20)
    if sid == "TMA_V2":                                               # stays LIVE, as the real KILL leaves it
        return {"ok": False, "remaining": 1, "watching": False}
    MODES[sid] = "PAPER"
    return {"ok": True, "remaining": 0, "mode_flipped": True}


AG._targets = lambda: json.loads(json.dumps(TARGETS))
KS.kill = kill
MODES = {}
KS._mode = lambda sid: MODES.get(sid, "LIVE")
KS.eligibility = lambda: {}
broker_truth.LEDGER.clear()

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
U.start(PORT)
from playwright.sync_api import sync_playwright                        # noqa: E402

MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = os.environ.get("CHROME") or (MAC if os.path.exists(MAC) else "/usr/bin/google-chrome")
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
SET = U.app_settings_api.SETTINGS_FILE
SET.parent.mkdir(parents=True, exist_ok=True)
POS = {"open": [], "closed": [{"tradingsymbol": "NIFTY26NOV25500CE", "pnl": 138353}]}
WIDE, PHONE = (1440, 900), (390, 844)
fails, N = [], [0]
STOP, DLG, STATE = "[data-testid=stop-trading]", "[data-testid=stop-dialog]", "[data-testid=stop-state]"


def check(tc, cond, msg, detail=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + (f"  -> {str(detail)[:400]}" if detail and not cond else ""))
    if not cond:
        fails.append(tc)


def meters(route):
    ids = [s for s in unquote(route.request.url.split("strategies=")[-1].split("&")[0]).split(",") if s]
    route.fulfill(json={"ok": True, "meters": {s: METERS[s] for s in ids if s in METERS}, "errors": {}})


def reply(body):
    return lambda route: route.fulfill(json=body)


def scene(layout="modern", theme="arcade", level="admin"):
    SET.write_text(json.dumps({"dashboard_layout": layout, "theme": theme}))
    U.LICENSE.update(ui_level=level, strategies=["*"] if level == "admin" else ["IC_V2", "TMA_V2", "TSG_V1", "VET_V1"])


def open_page(b, size, path="/", guard=True, kill=None):
    phone = size[0] < 700
    ctx = b.new_context(viewport={"width": size[0], "height": size[1]}, timezone_id="Asia/Kolkata", device_scale_factor=2, has_touch=phone, is_mobile=phone)
    pg = ctx.new_page()
    pg.clock.set_fixed_time("2026-11-17T11:42:00+05:30")
    # ── UI_ONE_LOOK_20261225 ── (TD-360) the KILL bar tested here stands above the old strategy panels; the one panel's buttons: test_ui_panel.py
    pg.add_init_script("localStorage.setItem('scalp.strategyHost.focusId','TMA_V2'); localStorage.setItem('scalp.panel','old');")
    for url, body in (("**/api/fleet/today", FLEET), ("**/api/fleet/indices", INDICES), ("**/market_indices", MARKET), ("**/positions/today*", POS),
                      ("**/paper_trades", {"open": [], "closed": []}), ("**/system/license", dict(U.LICENSE, status="VALID", valid=True))):
        pg.route(url, reply(body))
    pg.route("**/api/replay/meters*", meters)
    pg.route("**/api/replay/find*", lambda r: r.fulfill(status=404, json={"detail": "no trade"}))
    if not guard:
        pg.route("**/api/guard/**", lambda r: r.fulfill(status=404, json={"detail": "Not Found"}))
    if kill:
        pg.route("**/api/kill/eligibility", lambda r: r.fulfill(json=kill))
    pg.goto(f"http://preview.test:{PORT}/#{path}", wait_until="domcontentloaded")
    pg.wait_for_selector("nav a", timeout=60000)
    return pg


def clear():
    """A new day: no state, no result, no limits, every strategy LIVE."""
    MODES.clear()
    AG.STATE_PATH.unlink(missing_ok=True)
    AG._reset_for_tests()


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, f"guard-{name}.png"))


TOPS = """() => { const o = {}; document.querySelectorAll('#root [data-testid], #root [data-dash-part], #root h2').forEach((e, i) => {
  const k = e.dataset.testid || e.dataset.dashPart || e.textContent.slice(0, 20); if (!/^stop-/.test(k) && !(k in o)) o[k] = Math.round(e.getBoundingClientRect().top); }); return o; }"""
OVER = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
FITS = "s => { const r = document.querySelector(s).getBoundingClientRect(); return r.width > 0 && r.left >= 0 && r.right <= innerWidth + 0.5 && r.top >= 0 && r.bottom <= innerHeight + 0.5; }"
BOX = "s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom, r.width, r.height]; }"


def press(pg, text):
    pg.locator(DLG).get_by_role("button", name=text, exact=True).click()


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])

    print("The button")
    for layout in ("modern", "classic", "legacy"):
        for theme in ("arcade", "kolam"):
            for size, tag in ((WIDE, "1440"), (PHONE, "390")):
                scene(layout=layout, theme=theme)
                at = f"{layout} {theme} {tag}"
                pg = open_page(b, size, guard=False)
                pg.wait_for_selector("nav a", timeout=60000)
                pg.wait_for_timeout(2500)
                before, gone = pg.evaluate(TOPS), pg.locator(STOP).count()
                pg.context.close()
                pg = open_page(b, size)
                pg.wait_for_selector(STOP, timeout=60000)
                pg.wait_for_timeout(2500)
                after = pg.evaluate(TOPS)
                shot(pg, f"dash-{layout}-{theme}-{tag}")
                box = pg.evaluate(BOX, STOP)
                check("TC-ACCG-0130", pg.locator(STOP).count() == 1 and pg.evaluate(FITS, STOP) and pg.evaluate(OVER) <= 0 and box[5] >= 24,
                      f"{at}: one Stop button, on screen without scrolling, {box[5]:.0f} px high")
                moved = {k: (v, after.get(k)) for k, v in before.items() if after.get(k) != v}
                check("TC-ACCG-0131", len(before) >= 1 and not moved, f"{at}: everything stands where it stood without it ({len(before)} places)", moved)
                if gone:
                    check("TC-ACCG-0132", False, f"{at}: a backend without this feature shows no dead button")
                pg.context.close()
    check("TC-ACCG-0132", True, "a backend without this feature shows no dead button")

    print("No new trades today")
    for size, tag, theme in ((WIDE, "1440", "arcade"), (PHONE, "390", "kolam")):
        clear()
        scene(theme=theme)
        pg = open_page(b, size)
        pg.click(STOP)
        pg.wait_for_selector(DLG)
        pg.wait_for_timeout(300)
        shot(pg, f"choose-{tag}")
        txt = pg.inner_text(DLG)
        check("TC-ACCG-0133", "Open trades keep their stops and exits" in txt and "Ends by itself" in txt and "PAPER once it is flat" in txt and "PAPER trading goes on" in txt,
              f"{tag}: the dialog explains both choices", txt)
        check("TC-ACCG-0133b", pg.evaluate(FITS, DLG + " > div") and not AG.no_new_trades(), f"{tag}: it fits the screen, and opening it changes nothing")
        press(pg, "No new trades today")
        pg.wait_for_selector(STATE)
        pg.wait_for_timeout(300)
        shot(pg, f"stopped-{tag}")
        check("TC-ACCG-0134", "No new trades today, set at 11:42 by the Stop button." in pg.inner_text(STATE) and bool(AG.no_new_trades()) and not KILLS,
              f"{tag}: the Dashboard says so in plain words; nothing is closed", pg.inner_text(STATE))
        pg.reload()
        pg.wait_for_selector(STATE, timeout=60000)
        pg.locator(STATE).get_by_role("button", name="Allow again").click()
        pg.wait_for_selector(DLG)
        shot(pg, f"allow-{tag}")
        check("TC-ACCG-0135", "entry time has passed today" in pg.inner_text(DLG), f"{tag}: lifting it says which strategies wait for the next day")
        press(pg, "Allow new trades")
        pg.wait_for_selector(STATE, state="detached")
        check("TC-ACCG-0135b", not AG.no_new_trades(), f"{tag}: lifted, the line is gone")
        pg.context.close()

    print("Close everything")
    for size, tag, theme, level in ((WIDE, "1440", "arcade", "admin"), (PHONE, "390", "kolam", "user")):
        clear()
        KILLS.clear()
        GO.clear()
        scene(theme=theme, level=level)
        pg = open_page(b, size)
        pg.click(STOP)
        press(pg, "Close everything…")
        pg.wait_for_selector(DLG + " >> text=P&L since entry")
        pg.wait_for_timeout(300)
        shot(pg, f"confirm-{tag}")
        txt = pg.inner_text(DLG)
        names = ["Icarus", "Timberwolf", "Tigris", "Velvet"] if level == "user" else ["Icarus IC V2", "Timberwolf TMA V2", "Tigris TSG V1", "Velvet VET V1"]
        check("TC-ACCG-0136", all(n in txt for n in names) and "−₹12,350" in txt and "P&L not known" in txt and "nothing open" in txt and "SELL 195 NIFTY26N1725300CE" in txt,
              f"{tag}: every strategy with its legs and P&L, named as on the rest of the page", txt)
        check("TC-ACCG-0136b", not KILLS and not AG.no_new_trades(), f"{tag}: nothing is sent before the second press")
        press(pg, "Close everything")
        pg.wait_for_selector(DLG + " >> text=closing…")
        pg.wait_for_timeout(1200)
        shot(pg, f"closing-{tag}")
        txt = pg.inner_text(DLG)
        check("TC-ACCG-0137", txt.count("closing…") == 3 and txt.count("waiting") == 1 and pg.locator(STOP).count() == 1, f"{tag}: strategy by strategy, live", txt)
        press(pg, "Close window")
        check("TC-ACCG-0137b", "Closing everything: 0 of 4 done" in pg.inner_text(STATE), f"{tag}: the window can be closed; the Dashboard keeps the count", pg.inner_text(STATE))
        pg.click(STOP)
        check("TC-ACCG-0138", "Closing everything" in pg.text_content(DLG + " h3") and len(KILLS) == 3, f"{tag}: pressing Stop again shows the running one, it starts nothing", KILLS)
        GO.set()
        pg.wait_for_selector(DLG + " >> text=STILL OPEN", timeout=20000)
        pg.wait_for_selector(DLG + " >> text=finished at", timeout=20000)
        shot(pg, f"result-{tag}")
        txt = pg.inner_text(DLG)
        check("TC-ACCG-0139", txt.count("closed") >= 2 and "1 still open. Check Kite" in txt and "nothing open" in txt and sorted(KILLS) == ["IC_V2", "TMA_V2", "TSG_V1", "VET_V1"],
              f"{tag}: the result per strategy, each asked once", (txt, KILLS))
        pg.reload()
        pg.wait_for_selector(STATE, timeout=60000)
        pg.wait_for_timeout(800)
        shot(pg, f"after-{tag}")
        txt = pg.inner_text(STATE)
        check("TC-ACCG-0139b", "still open" in txt and names[1] in txt and "No new trades today" in txt and pg.evaluate(OVER) <= 0, f"{tag}: the result stays on the Dashboard after a reload", txt)
        pg.context.close()

    print("The open positions cannot be read at the end")
    real = AG._targets, AG._live_legs, AG._read_book_again
    AG._targets = lambda: json.loads(json.dumps(TARGETS[:1]))
    AG._read_book_again = lambda job: (setattr(AG, "_live_legs", lambda: ([], ["trades: database is locked"])), real[2](job))[1]
    for size, tag, theme in ((WIDE, "1440", "arcade"), (PHONE, "390", "kolam")):
        clear()
        GO.set()
        AG._live_legs = real[1]
        scene(theme=theme)
        pg = open_page(b, size)
        pg.click(STOP)
        press(pg, "Close everything…")
        pg.wait_for_selector(DLG + " >> text=P&L since entry")
        press(pg, "Close everything")
        pg.wait_for_selector(DLG + " >> text=finished at", timeout=20000)
        shot(pg, f"lastlook-{tag}")
        txt = pg.inner_text(DLG)
        check("TC-ACCG-0210", "Open positions could not be read at the end. Check Kite." in txt and pg.evaluate(FITS, DLG + " > div"),
              f"{tag}: the result says so under the strategies", txt)
        press(pg, "Close window")
        shot(pg, f"lastlook-line-{tag}")
        txt = pg.inner_text(STATE)
        check("TC-ACCG-0210b", "open positions could not be read at the end, check Kite" in txt and "Everything was closed" not in txt and pg.evaluate(OVER) <= 0,
              f"{tag}: and so does the line on the Dashboard; it does not say that everything was closed", txt)
        pg.context.close()
    AG._targets, AG._live_legs, AG._read_book_again = real

    print("What the line on the Dashboard says about a run that did not end as usual")
    def job(state, **rows):
        AG._S["job"] = {"day": AG._today().isoformat(), "at": "11:40", "by": "button", "state": state, "ended": "11:41" if state == "done" else None, "known": True,
                        "rows": [{"id": sid, "legs": 2, "detail": "", **(r if isinstance(r, dict) else {"state": r})} for sid, r in rows.items()]}
    NOT_SEEN = {"state": "closed", "unchecked": True, "detail": "The app could not check at the broker whether anything is left. Look there yourself."}
    LINES = (("TC-ACCG-0273", "after an app restart in the middle it names what to check", ("interrupted", {"IC_V2": "closed", "TMA_V2": "unknown"}),
              "Close everything at 11:40 was interrupted by an app restart: check Timberwolf TMA V2 in Kite."),
             ("TC-ACCG-0273b", "all of it closed by now: said, but not \"everything was closed\"", ("interrupted", {"IC_V2": "closed", "TMA_V2": "closed"}),
              "Close everything at 11:40 was interrupted by an app restart. Its strategies are closed by now."),
             ("TC-ACCG-0273c", "closed, but not checked at the broker: it says where to look", ("done", {"IC_V2": "closed", "TMA_V2": NOT_SEEN}),
              "Close everything at 11:40: check Timberwolf TMA V2 in Kite."),
             ("TC-ACCG-0273d", "one open and one not known: both, each in its own words", ("done", {"IC_V2": "still_open", "TMA_V2": "unknown"}),
              "Close everything at 11:40: Icarus IC V2 still open; check Timberwolf TMA V2 in Kite."),
             ("TC-ACCG-0273e", "all closed and checked", ("done", {"IC_V2": "closed", "TMA_V2": "closed"}), "Everything was closed at 11:40."))
    for size, tag, theme in ((WIDE, "1440", "arcade"), (PHONE, "390", "kolam")):
        clear()
        scene(theme=theme)
        pg = open_page(b, size)
        for tc, msg, (state, rows), want in LINES:
            job(state, **rows)
            pg.reload()
            pg.wait_for_selector(STATE, timeout=60000)
            pg.wait_for_timeout(500)
            txt = " ".join(pg.inner_text(STATE).split())
            check(tc, txt == f"{want} Details" and pg.evaluate(OVER) <= 0, f"{tag}: {msg}", txt)
            if tc == "TC-ACCG-0273":
                shot(pg, f"cut-line-{tag}")
                pg.get_by_role("button", name="Details").click()
                shot(pg, f"cut-{tag}")
                txt = pg.inner_text(DLG)
                check("TC-ACCG-0274", "not known" in txt and "Started at 11:40, interrupted by an app restart." in txt and pg.evaluate(FITS, DLG + " > div")
                      and pg.locator(DLG).get_by_role("button", name="Try again…").count() == 1, f"{tag}: the result says so too, and offers another try", txt)
        clear()
        paper = [{**TARGETS[1], "can_close": False}]
        pg.route("**/api/guard/open", lambda r: r.fulfill(json={"ok": True, "running": False, "known": True, "rows": paper}))
        pg.reload()
        pg.click(STOP)
        press(pg, "Close everything…")
        pg.wait_for_selector(DLG + " >> text=P&L since entry")
        shot(pg, f"notlive-{tag}")
        txt = pg.inner_text(DLG)
        check("TC-ACCG-0275", "Not in LIVE mode, so this does not close it. Set it to LIVE first, or close it in Kite and delete its stop order (GTT) there too." in txt
              and pg.evaluate(FITS, DLG + " > div"), f"{tag}: a LIVE trade of a strategy set to PAPER: the dialog says before the press that it stays, and what to do", txt)
        pg.context.close()

    print("Classic and Legacy")
    clear()
    AG.stop_new_trades("loss")
    for layout in ("classic", "legacy"):
        for size, tag in ((WIDE, "1440"), (PHONE, "390")):
            scene(layout=layout, theme="kolam" if layout == "legacy" else "arcade")
            pg = open_page(b, size)
            pg.wait_for_selector(STOP, timeout=60000)
            pg.wait_for_timeout(1200)
            shot(pg, f"{layout}-{tag}")
            check("TC-ACCG-0140", pg.evaluate(FITS, STOP) and "by the loss limit" in pg.inner_text(STATE) and pg.evaluate(OVER) <= 0, f"{layout} {tag}: the button and the line")
            pg.click(STOP)
            press(pg, "Close everything…")
            pg.wait_for_selector(DLG + " >> text=P&L since entry")
            txt = pg.inner_text(DLG)
            check("TC-ACCG-0140b", "Icarus IC V2" in txt and "Iron Condor" not in txt, f"{layout} {tag}: the dialog names the strategies as the page does", txt)
            pg.context.close()

    print("Settings")
    clear()
    for size, tag, level in ((WIDE, "1440", "admin"), (PHONE, "390", "user")):
        AG.set_limits({})
        scene(level=level, theme="arcade" if level == "admin" else "kolam")
        pg = open_page(b, size, "/settings")
        pg.get_by_text("App Settings").first.click()
        lim = pg.locator("[data-testid=loss-limit]")
        lim.wait_for(timeout=30000)
        lim.scroll_into_view_if_needed()
        val = lambda k: pg.input_value(f"#loss-{k}")
        check("TC-ACCG-0141", [val(k) for k in ("warn", "stop", "close")] == ["", "", ""] and pg.is_disabled("#loss-close") and not pg.is_checked("#loss-close-on"),
              f"{tag} {level}: all empty and off to begin with")
        pg.fill("#loss-warn", "9000")
        pg.fill("#loss-stop", "5,000")
        lim.get_by_role("button", name="Save limits").click()
        lim.get_by_role("status").wait_for()
        check("TC-ACCG-0142", "cannot be more than" in lim.get_by_role("status").inner_text() and not any(AG.status()["limits"].values()), f"{tag}: a wrong order is refused, with the reason",
              lim.get_by_role("status").inner_text())
        pg.fill("#loss-warn", "5,000")
        pg.fill("#loss-stop", "10000")
        pg.check("#loss-close-on")
        lim.get_by_role("button", name="Save limits").click()
        check("TC-ACCG-0143", "Enter the amount" in lim.get_by_role("status").inner_text(), f"{tag}: ticked without an amount is not saved")
        pg.fill("#loss-close", "₹1,50,000")
        lim.get_by_role("button", name="Save limits").click()
        lim.get_by_text("Saved.").wait_for()
        pg.wait_for_timeout(300)
        shot(pg, f"settings-{tag}")
        check("TC-ACCG-0144", AG.status()["limits"] == {"warn": 5000.0, "stop": 10000.0, "close": 150000.0} and val("close") == "1,50,000" and pg.evaluate(OVER) <= 0,
              f"{tag}: saved, shown the Indian way", AG.status()["limits"])
        pg.uncheck("#loss-close-on")
        lim.get_by_role("button", name="Save limits").click()
        pg.wait_for_timeout(600)
        check("TC-ACCG-0144b", AG.status()["limits"]["close"] is None and AG.status()["limits"]["stop"] == 10000.0, f"{tag}: unticking switches only the last one off")
        pg.context.close()
    print("A device that may only look, and a book that cannot be read")
    LOOK = "This device can look, but it cannot change anything. To allow it, open Connections on the computer."
    refused = lambda r: r.fulfill(status=403, json={"code": "control_refused", "detail": LOOK}) if r.request.method == "POST" else r.fallback()
    for size, tag in ((WIDE, "1440"), (PHONE, "390")):
        clear()
        KILLS.clear()
        scene()
        pg = open_page(b, size)
        pg.route("**/api/guard/**", refused)
        for first, second in (("No new trades today", None), ("Close everything…", "Close everything")):
            pg.click(STOP)
            press(pg, first)
            if second:
                pg.wait_for_selector(DLG + " >> text=P&L since entry")
                press(pg, second)
            pg.locator(DLG).get_by_role("alert").wait_for(timeout=10000)
            txt = pg.locator(DLG).get_by_role("alert").inner_text()
            check("TC-ACCG-0174", LOOK in txt and "did not answer" not in txt and not KILLS and not AG.no_new_trades(),
                  f"{tag}: \"{second or first}\" on a device that may only look: the dialog says why, not \"try again\"", txt)
            if second:
                shot(pg, f"refused-{tag}")
                check("TC-ACCG-0174b", "Nothing was closed" in txt, f"{tag}: and that nothing was closed", txt)
            pg.keyboard.press("Escape")
            pg.locator(DLG).click(position={"x": 2, "y": 2}) if pg.locator(DLG).count() else None
        pg.goto(f"http://preview.test:{PORT}/#/settings")
        pg.get_by_text("App Settings").first.click()
        lim = pg.locator("[data-testid=loss-limit]")
        lim.wait_for(timeout=30000)
        pg.fill("#loss-warn", "5000")
        lim.get_by_role("button", name="Save limits").click()
        lim.get_by_role("status").wait_for()
        txt = lim.get_by_role("status").inner_text()
        check("TC-ACCG-0174c", LOOK in txt and not any(AG.status()["limits"].values()), f"{tag}: Save limits says the same", txt)
        pg.context.close()

        pg = open_page(b, size)
        blind = [{"id": "IC_V2", "can_close": True, "known": False, "pnl": 0.0, "legs": []}, {"id": "VET_V1", "can_close": True, "known": False, "pnl": 0.0, "legs": []}]
        pg.route("**/api/guard/open", lambda r: r.fulfill(json={"ok": True, "running": False, "rows": blind}))
        pg.click(STOP)
        press(pg, "Close everything…")
        pg.wait_for_selector(DLG + " >> text=Icarus")
        shot(pg, f"unread-{tag}")
        txt = pg.inner_text(DLG)
        check("TC-ACCG-0175", "nothing open" not in txt and txt.count("open positions could not be read") == 2, f"{tag}: the trade book cannot be read: the dialog says so, never \"nothing open\"", txt)
        check("TC-ACCG-0175b", pg.locator(DLG).get_by_role("button", name="Close everything", exact=True).count() == 1, f"{tag}: closing stays possible")
        pg.route("**/api/guard/open", lambda r: r.fulfill(json={"ok": True, "running": False, "known": False, "rows": []}))
        press(pg, "Back")
        press(pg, "Close everything…")
        pg.locator(DLG).get_by_role("alert").wait_for(timeout=10000)
        txt2 = pg.inner_text(DLG)
        check("TC-ACCG-0175c", "Open positions could not be read. Check Kite." in txt2 and "no LIVE position is open" not in txt2, f"{tag}: no strategy LIVE and the book cannot be read: it does not say that nothing is open", txt2)
        pg.context.close()
    print("KILL on a strategy that is not running")
    clear()
    scene("legacy")
    pg = open_page(b, WIDE)
    report = {"ok": False, "remaining": 2, "mode_flipped": False, "detail": ["manager not running"]}
    pg.route("**/api/kill/eligibility", lambda r: r.fulfill(json={"TMA_V2": {"eligible": True, "mode": "LIVE", "reason": "LIVE mode"}}))
    pg.route("**/api/kill/TMA_V2", lambda r: r.fulfill(json=report))
    for extra, want in (({"not_running": True}, "2 position(s) still open — close them in Kite."), ({"not_running": False}, "2 position(s) still open — check Kite, then retry.")):
        report.update(extra)
        pg.get_by_role("button", name="KILL", exact=True).click(timeout=30000)
        pg.get_by_role("button", name="CONFIRM KILL", exact=False).click()
        pg.wait_for_selector("text=KILL INCOMPLETE")
        pg.wait_for_timeout(300)
        txt = pg.inner_text("body")
        check("TC-ACCG-0192", want in txt, "KILL left legs open, strategy " + ("not running: close them in Kite" if extra["not_running"] else "running: check Kite, then retry"),
              txt[txt.find("KILL INCOMPLETE"):][:200])
    shot(pg, "kill-not-running")
    pg.context.close()

    print("Allow again, with a closing limit")
    for size, tag in ((WIDE, "1440"), (PHONE, "390")):
        for close, fired, want in ((20000, {}, True), (20000, {"day": "2026-11-17", "levels": {"close": 20000.0}}, False), (None, {}, False)):
            clear()
            AG.set_limits({"stop": 10000, "close": close})
            AG.stop_new_trades("loss")
            AG._S["fired"] = fired
            scene()
            pg = open_page(b, size)
            pg.locator(STATE).get_by_role("button", name="Allow again").click(timeout=30000)
            txt = pg.inner_text(DLG)
            check("TC-ACCG-0262", ("It still closes everything at a loss of ₹20,000." in txt) is want and pg.evaluate(FITS, DLG + " > div"),
                  f"{tag}: new trades are allowed again" + (": the closing limit goes on, with its amount" if want else ", no closing limit" if not close else ", it has closed everything already"), txt)
            pg.context.close()
    clear()

    print("KILL: what is left at the broker")
    LEFT = ["The entry order BUY 130 NIFTY26N1725050CE still waits at the broker, and the app could not cancel it. Cancel it in Kite.",
            "Still open at the broker: SELL 65 NIFTY26N1725050CE. Close it in Kite, unless these are your own lots."]
    DONE = {"ok": True, "strategy_id": "TMA_V2", "closed": 2, "held": 2, "remaining": 0, "mode_flipped": True, "detail": [], "left": [], "checked": True}
    for size, tag, layout in ((WIDE, "1440", "legacy"), (PHONE, "390", "legacy")):
        scene(layout)
        pg = open_page(b, size)
        report, live, hold = {}, [True], [False]

        def killed(r):
            live[0] = False
            pg.wait_for_timeout(700) if hold[0] else None
            r.fulfill(json=report)
        pg.route("**/api/kill/eligibility", lambda r: r.fulfill(json={"TMA_V2": {"eligible": live[0], "mode": "LIVE" if live[0] else "PAPER", "reason": "LIVE mode"}}))
        pg.route("**/api/kill/TMA_V2", killed)

        def press_kill():
            live[0] = True
            pg.get_by_role("button", name="KILL", exact=True).click(timeout=30000)
            pg.get_by_role("button", name="CONFIRM KILL", exact=False).click()
        report.update(DONE, ok=False, left=LEFT)
        hold[0] = True
        press_kill()
        pg.get_by_text("it can take up to three minutes").wait_for(timeout=5000)
        shot(pg, f"kill-busy-{tag}")
        check("TC-ACCG-0261", pg.get_by_role("button", name="KILLING…").count() == 1 and pg.evaluate(OVER) <= 0, f"{tag}: while it runs, it says how long it can take")
        hold[0] = False
        box = pg.locator("[data-testid=kill-left]")
        box.wait_for(timeout=10000)
        pg.wait_for_timeout(300)
        shot(pg, f"kill-left-{tag}")
        txt, body = box.inner_text(), pg.inner_text("body")
        check("TC-ACCG-0259", "its trades are closed and it is on PAPER, but look in Kite now" in txt and all(t in txt for t in LEFT) and "KILL INCOMPLETE" not in body
              and "KILL complete" not in body and pg.get_by_role("button", name="KILL", exact=True).count() == 0 and pg.evaluate(OVER) <= 0,
              f"{tag}: closed, and something is left at the broker: each thing is named, it does not say that KILL failed", txt)
        box.get_by_role("button", name="dismiss").click()
        check("TC-ACCG-0259b", box.count() == 0, f"{tag}: it stays until it is dismissed")
        pg.context.close()
        for seen, tc, msg in ((False, "TC-ACCG-0260", "closed, and the broker could not be asked: it says so"), (True, "TC-ACCG-0260b", "closed, and nothing is left: only that")):
            pg = open_page(b, size)
            live[0] = True
            pg.route("**/api/kill/eligibility", lambda r: r.fulfill(json={"TMA_V2": {"eligible": live[0], "mode": "LIVE" if live[0] else "PAPER", "reason": "LIVE mode"}}))
            pg.route("**/api/kill/TMA_V2", killed)
            report.update(DONE, checked=seen, left=[], ok=True)
            press_kill()
            pg.get_by_text("KILL complete").wait_for(timeout=10000)
            txt = pg.inner_text("body")
            check(tc, ("could not check at the broker whether anything is left" in txt) is not seen and "KILL INCOMPLETE" not in txt, f"{tag}: {msg}", txt[txt.find("KILL complete"):][:300])
            shot(pg, f"kill-unchecked-{tag}") if not seen else None
            pg.context.close()

    print("KILL: its answer cannot reach the page")
    BROKE, LOST = "The connection to the app broke off.", "it has no result of this KILL"
    for size, tag in ((WIDE, "1440"), (PHONE, "390")):
        for tc, reached, quiet, msg in (("TC-ACCG-0263", True, 0, "the request breaks off: it says so, and the result comes when the app has it"),
                                        ("TC-ACCG-0263b", False, 0, "the KILL never reached the app: it says that there is no result, and does not show an older one"),
                                        ("TC-ACCG-0263c", True, 3000, "the app does not answer for a while: the KILL bar stays, and the result still comes")):
            scene("legacy")
            pg = open_page(b, size)
            down, st = [False], {"eligible": True, "mode": "LIVE", "reason": "LIVE mode", "in_flight": False, "last": dict(DONE, closed=9, id=1.5)}

            def cut(r):
                if reached:
                    st.update(in_flight=True, last=None)
                down[0] = quiet > 0
                r.abort()
            pg.route("**/api/kill/eligibility", lambda r: r.abort() if down[0] else r.fulfill(json={"TMA_V2": st}))
            pg.route("**/api/kill/TMA_V2", cut)
            pg.get_by_role("button", name="KILL", exact=True).click(timeout=30000)
            pg.get_by_role("button", name="CONFIRM KILL", exact=False).click()
            pg.get_by_text(BROKE).wait_for(timeout=5000)
            pg.wait_for_timeout(quiet or 300)
            txt = pg.inner_text("body")
            mid = BROKE in txt and "KILL INCOMPLETE" not in txt and "9 position(s)" not in txt and pg.evaluate(OVER) <= 0
            if reached:
                mid = mid and pg.get_by_role("button", name="KILLING…").count() == 1
                shot(pg, f"kill-broken-{tag}") if tc == "TC-ACCG-0263" else None
                st.update(in_flight=False, eligible=False, mode="PAPER", last=dict(DONE, ok=False, left=LEFT, id=2.5))
                down[0] = False
                pg.locator("[data-testid=kill-left]").wait_for(timeout=10000)
                end = BROKE not in pg.inner_text("body")
            else:
                pg.get_by_text(LOST).wait_for(timeout=10000)
                txt = pg.inner_text("body")
                end = BROKE not in txt and "If TMA_V2 is still LIVE, press KILL again." in txt and "9 position(s)" not in txt and "KILL INCOMPLETE" not in txt
                shot(pg, f"kill-lost-{tag}")
            check(tc, mid and end, f"{tag}: {msg}", (mid, end, txt[:300]))
            pg.context.close()
        st = {"eligible": True, "mode": "LIVE", "reason": "LIVE mode", "in_flight": True, "last": None}
        scene("legacy")
        pg = open_page(b, size, kill={"TMA_V2": st})
        pg.get_by_role("button", name="KILLING…").wait_for(timeout=30000)
        mid = pg.get_by_text("it can take up to three minutes").count() == 1
        st.update(in_flight=False, eligible=False, mode="PAPER", last=dict(DONE, id=3.5))
        pg.get_by_text("KILL complete").wait_for(timeout=10000)
        check("TC-ACCG-0264", mid, f"{tag}: the page is opened while a KILL runs: it says so, and shows the result at the end")
        pg.context.close()
    b.close()

print(f"\n{N[0] - len(fails)} of {N[0]} checks passed" + (f"; FAILED: {sorted(set(fails))}" if fails else ""))
sys.exit(1 if fails else 0)
