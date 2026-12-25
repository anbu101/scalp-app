"""
test_ui_car.py — CAR_SCREEN_20261223: Scalp on a car display (CarPlay, about 280 x 240 points).
Real browser, BUILT frontend, canned Dashboard scenes. Unlike the other UI suites it may run while
Scalp is open: the page is served on a port of its own, and the browser is told to send :47321 there
and every other host nowhere, so the running app is never reached.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_car.py [--shots FOLDER]   [CHROME=/path/to/chrome]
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
SET.write_text(json.dumps({"dashboard_layout": "modern", "theme": "arcade", "pages": {"fleet": True}}))
U.LICENSE.update(ui_level="admin", strategies=["*"])
POS = {"open": [], "closed": [{"tradingsymbol": "NIFTY26NOV25500CE", "pnl": 138353}]}
PAGES = ["/", "/analytics", "/paper-trades", "/settings", "/connections", "/fleet"]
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


def open_page(b, w, h, path="/", touch=True, more=()):
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", device_scale_factor=2, has_touch=touch, is_mobile=touch)
    pg = ctx.new_page()
    pg.clock.set_fixed_time("2026-11-17T13:05:00+05:30")
    pg.add_init_script("localStorage.setItem('scalp.strategyHost.focusId','TMA_V2');")
    for url, body in (("**/status", {"backend": "UP", "engine": "RUNNING", "market": "OPEN", "mode": "LIVE", "trading_day": True}), ("**/zerodha/status", {"configured": True, "connected": True}), ("**/api/fleet/today", FLEET), ("**/api/fleet/indices", INDICES), ("**/market_indices", MARKET), ("**/positions/today*", POS),
                      ("**/paper_trades", {"open": [], "closed": []}),   # an error here makes the page retry without a pause
                      ("**/system/license", dict(U.LICENSE, status="VALID", valid=True)), *more):
        pg.route(url, reply(body))
    pg.route("**/api/replay/meters*", meters)
    pg.route("**/api/replay/find*", lambda r: r.fulfill(status=404, json={"detail": "no trade"}))
    pg.goto(f"http://preview.test:{PORT}/#{path}", wait_until="domcontentloaded")
    return pg


BOX = "s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"
CLASH = """() => { const bell = document.querySelector('button[title=Notifications]'); if (!bell) return 'no bell'; const b = bell.getBoundingClientRect();
  const hit = q => q.left < b.right - 1 && q.right > b.left + 1 && q.top < b.bottom - 1 && q.bottom > b.top + 1;
  return [...document.querySelectorAll('#root h1, #root button, #root a, #root select')].filter(e => { if (e === bell) return false;
    if (e.tagName !== 'H1') return hit(e.getBoundingClientRect()); const r = document.createRange(); r.selectNodeContents(e); return [...r.getClientRects()].some(hit);
  }).map(e => e.textContent.trim().slice(0, 30)).join(', '); }"""
STATE = """() => ({ car: document.documentElement.hasAttribute('data-car'), zoom: document.documentElement.style.zoom,
  bar: !!document.querySelector('[data-testid=car-bar]'), labels: document.body.innerText.includes('Connect') && [...document.querySelectorAll('nav a')].some(a => a.innerText.includes('Analytics')),
  over: document.documentElement.scrollWidth - document.documentElement.clientWidth })"""


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, name + ".png"))


def ready(pg, ms=700):
    pg.wait_for_selector("nav a", timeout=30000)
    pg.wait_for_timeout(ms)


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])

    print("The car display")
    for w, h, pg in [(w, h, open_page(b, w, h)) for w, h in ((280, 240), (340, 240), (400, 240))]:
        pg.wait_for_selector("[data-testid=calm-hero-figure]", timeout=30000)
        ready(pg)
        bar, fig, split = (pg.evaluate(BOX, s) for s in ("[data-testid=car-bar]", "[data-testid=calm-hero-figure]", "[data-testid=calm-hero-split]"))
        shot(pg, f"dash-{w}x{h}")
        check("TC-CAR-0001", bool(bar) and abs(bar[3] - h) < 1.5 and abs(bar[2] - w) < 1.5 and bar[3] - bar[1] <= 45,
              f"{w}x{h}: one bar along the bottom, at most 45 points tall")
        if not bar:
            pg.context.close()
            continue
        check("TC-CAR-0002", bool(bar and fig and split) and fig[1] >= 0 and split[3] <= bar[1],
              f"{w}x{h}: the big number and its closed / open / from-high line show without scrolling")
        tabs = pg.evaluate("[...document.querySelectorAll('[data-testid=car-bar] a')].map(a => { const r = a.getBoundingClientRect(); return [r.left, r.right, a.getAttribute('aria-label'), a.scrollWidth > a.clientWidth]; })")
        total = pg.evaluate("(() => { const e = document.querySelector('[data-testid=car-total]'); const r = e.getBoundingClientRect(); return [e.innerText, r.left, r.right]; })()")
        check("TC-CAR-0003", len(tabs) == 6 and all(t[1] - t[0] >= 28 and t[2] and not t[3] for t in tabs)
              and all(tabs[i][1] <= tabs[i + 1][0] + 0.5 for i in range(5)) and tabs[-1][1] <= total[1] + 0.5 and total[2] <= w + 0.5,
              f"{w}x{h}: six tabs, 28 points wide or more, none over another or over the total")
        check("TC-CAR-0004", total[0].strip() == "+₹1,38,353", f"{w}x{h}: the bar shows today's total ({total[0].strip()})")
        pg.context.close()

    for word, url, body in (("Trading paused", "**/api/global_config", {"trade_on": False}), ("Zerodha signed out", "**/zerodha/status", {"configured": True, "connected": False, "session_expired": True})):
        pg = open_page(b, 280, 240, more=((url, body),))                # ── UI_SAY_IT_20261225 ── (TD-356) one word here, no lines: they would push the number out of sight
        said = pg.locator("[data-testid=car-state]")
        said.wait_for(timeout=30000)
        ready(pg)
        bar, split = (pg.evaluate(BOX, s) for s in ("[data-testid=car-bar]", "[data-testid=calm-hero-split]"))
        shot(pg, "off-" + word.split()[0].lower())
        check("TC-CAR-0014", said.inner_text().lower() == word.lower() and pg.locator("[data-testid=off-notices]").count() == 0 and split[3] <= bar[1],
              f"280x240, {word}: one word beside the time ({said.inner_text()}); the big number still shows without scrolling")
        pg.context.close()

    for x in PAGES:
        pg = open_page(b, 280, 240, x)
        ready(pg)
        shot(pg, "page-" + (x.strip("/") or "dashboard"))
        s = pg.evaluate(STATE)
        clash = pg.evaluate(CLASH)
        check("TC-CAR-0005", s["car"] and s["bar"] and s["over"] <= 0, f"{x}: car layout, nothing wider than the screen")
        check("TC-CAR-0006", clash == "", f"{x}: the title and the buttons are clear of the bell" + (f" (under it: {clash})" if clash else ""))
        if x != PAGES[-1]:
            pg.context.close()
    if fails:
        print(f"\n{N[0] - len(fails)}/{N[0]} checks passed; the car layout is missing or broken, the rest was not run")
        sys.exit(1)
    pg.tap("button[title=Notifications]")
    pg.wait_for_timeout(300)
    box, bar = pg.evaluate(BOX, "[data-testid=bell-panel]"), pg.evaluate(BOX, "[data-testid=car-bar]")
    shot(pg, "alerts")
    check("TC-CAR-0011", bool(box) and box[0] >= 0 and box[2] <= 280 and box[3] <= bar[1], "the alert list opens inside the screen, above the bar")
    pg.tap("button[title=Notifications]")
    pg.tap("[data-testid=car-bar] a[aria-label=Settings]")
    pg.wait_for_timeout(700)
    check("TC-CAR-0007", pg.evaluate("location.hash") == "#/settings", "a tap on a tab icon opens its page")

    q = open_page(b, 280, 240)
    q.wait_for_selector(".boot-overlay", timeout=30000)
    box = q.evaluate(BOX, ".boot-overlay > div:last-child")
    shot(q, "start-up")
    check("TC-CAR-0012", bool(box) and box[0] >= 0 and box[1] >= 0 and box[2] <= 280 and box[3] <= 240, "the start-up card fits the screen")
    q.context.close()

    print("Everything else stays as it was")
    pg.set_viewport_size({"width": 414, "height": 700})
    pg.wait_for_timeout(500)
    s = pg.evaluate(STATE)
    back = not s["car"] and not s["bar"] and s["zoom"] == "" and s["labels"]
    pg.set_viewport_size({"width": 280, "height": 240})
    pg.wait_for_timeout(500)
    s = pg.evaluate(STATE)
    check("TC-CAR-0008", back and s["car"] and s["bar"], "moved to the phone it is the phone layout, back in the car the car layout, with no reload")
    for w, h, t in ((390, 844, True), (320, 480, True), (667, 290, True), (1440, 900, False), (420, 700, False)):
        q = open_page(b, w, h, touch=t)
        ready(q)
        s = q.evaluate(STATE)
        check("TC-CAR-0009", not s["car"] and not s["bar"] and s["zoom"] == "", f"{w}x{h} is not a car: no zoom, no car bar")
        q.context.close()
    q = open_page(b, 390, 844, "/fleet")
    ready(q)
    check("TC-CAR-0013", q.evaluate(CLASH) == "", "phone, Fleet page: Sign out is clear of the bell (DEF-240)")
    q.context.close()
    q = open_page(b, 390, 700, "/connections")
    ready(q)
    q.evaluate("(() => { const i = document.createElement('input'); document.body.appendChild(i); i.focus({ preventScroll: true }); })()")
    q.set_viewport_size({"width": 390, "height": 290})
    q.wait_for_timeout(500)
    check("TC-CAR-0010", not q.evaluate(STATE)["car"], "a phone whose keyboard shortens the window keeps the phone layout")
    b.close()

print(f"\n{N[0] - len(fails)}/{N[0]} checks passed")
sys.exit(1 if fails else 0)
