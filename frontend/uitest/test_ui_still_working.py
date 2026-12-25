"""
test_ui_still_working.py — STILL_WORKING_20261224 (TD-343): when a strategy has stopped checking the market,
the Dashboard says so in its date line, where "feed error" already shows. Real browser, BUILT frontend, canned
Dashboard scenes. Like test_ui_car.py it is served on a port of its own and may run while Scalp is open.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_still_working.py [--shots FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import socket
import sys
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
from calm_fixture import INDICES, MARKET, METERS                       # noqa: E402
from dash_fixture import FLEET                                         # noqa: E402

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
SENTENCE = "Velvet has not checked the market since 10:42."
FEED = "span[title='fleet feed']"
fails, N = [], [0]


def check(tc, cond, msg):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}")
    if not cond:
        fails.append(tc)


def meters(route):
    ids = [s for s in unquote(route.request.url.split("strategies=")[-1].split("&")[0]).split(",") if s]
    route.fulfill(json={"ok": True, "meters": {s: METERS[s] for s in ids if s in METERS}, "errors": {}})


def reply(body):
    return lambda route: route.fulfill(json=body)


def open_page(b, layout, w, h, fleet, admin=True):
    SET.write_text(json.dumps({"dashboard_layout": layout, "theme": "dark"}))
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", device_scale_factor=2,
                        has_touch=w < 700, is_mobile=w < 700)
    pg = ctx.new_page()
    pg.clock.set_fixed_time("2026-11-17T13:05:00+05:30")
    lic = dict(U.LICENSE, status="VALID", valid=True, ui_level="admin" if admin else "user", strategies=["*"])
    for url, body in (("**/api/fleet/today", fleet), ("**/api/fleet/indices", INDICES), ("**/market_indices", MARKET),
                      ("**/positions/today*", {"open": [], "closed": []}), ("**/paper_trades", {"open": [], "closed": []}),
                      ("**/system/license", lic)):
        pg.route(url, reply(body))
    pg.route("**/api/replay/meters*", meters)
    pg.route("**/api/replay/find*", lambda r: r.fulfill(status=404, json={"detail": "no trade"}))
    pg.goto(f"http://preview.test:{PORT}/#/", wait_until="domcontentloaded")
    pg.wait_for_selector(".boot-overlay", state="detached", timeout=60000)       # the start-up card has gone …
    pg.wait_for_function("s => { const e = document.querySelector(s); return e && !e.innerText.includes('loading'); }",
                         arg=FEED, timeout=30000)                                 # … and the feed has answered
    pg.wait_for_timeout(700)
    return pg


def feed(pg):
    return pg.evaluate("""s => { const e = document.querySelector(s); const r = e.getBoundingClientRect();
      const bell = document.querySelector('button[title=Notifications]'); const b = bell && bell.getBoundingClientRect();
      return { text: e.innerText.trim(), color: getComputedStyle(e).color, left: r.left, right: r.right, bottom: r.bottom,
        over: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        under: !!b && r.left < b.right - 1 && r.right > b.left + 1 && r.top < b.bottom - 1 && r.bottom > b.top + 1 }; }""", FEED)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
    for layout, w, h, well in (("modern", 1440, 900, ""), ("modern", 390, 844, ""), ("modern", 280, 240, ""),
                               ("classic", 1440, 900, "books live"), ("classic", 390, 844, "live")):
        where = f"{layout} {w}x{h}"
        pg = open_page(b, layout, w, h, FLEET)
        ok = feed(pg)
        check("TC-BEAT-0160", ok["text"] == well, f"{where}: all is well (or an older backend without the field) → as before ({well or 'nothing'})")
        pg.context.close()
        pg = open_page(b, layout, w, h, dict(FLEET, trouble=None))
        same = feed(pg)
        check("TC-BEAT-0161", same == ok, f"{where}: the field is there and empty → not one pixel moves")
        pg.context.close()
        pg = open_page(b, layout, w, h, dict(FLEET, trouble=SENTENCE))
        bad = feed(pg)
        check("TC-BEAT-0162", SENTENCE in bad["text"] and bad["color"] != ok["color"] and bad["left"] >= 0 and bad["right"] <= w
              and bad["over"] <= max(0, ok["over"]) and not bad["under"], f"{where}: the sentence shows in the alarm colour, inside the screen, clear of the bell")
        if SHOTS:
            os.makedirs(SHOTS, exist_ok=True)
            pg.screenshot(path=os.path.join(SHOTS, f"still-working-{layout}-{w}.png"))
        if w == 1440 and layout == "modern":
            pg.route("**/api/fleet/today", lambda r: r.fulfill(json={"ok": False, "error": "db"}))
            pg.wait_for_function("document.body.innerText.includes('not updated since ')", timeout=15000)
            check("TC-BEAT-0163", SENTENCE not in pg.evaluate("document.body.innerText"), "the feed itself fails: that is what the line says, not an old sentence")
        pg.context.close()
    pg = open_page(b, "modern", 1440, 900, dict(FLEET, trouble=SENTENCE), admin=False)
    check("TC-BEAT-0164", SENTENCE in feed(pg)["text"], "a user who is not an admin sees it too")
    pg.context.close()
    b.close()

print(f"\n{N[0] - len(fails)}/{N[0]} checks passed")
sys.exit(1 if fails else 0)
# ── UI_SAY_IT_20261225 ── (TD-356) the expected words follow the app's new ones
