"""
test_ui_fleet_first.py — ── UI_FLEET_20261225 ── (TD-358): the Fleet Monitor's pages and the app's Fleet page in a real browser.
What needs you comes first on a phone, Log out is on screen at every width, "Got it" and the filters act at once, words stand
where codes stood, nothing is wider than the screen. A made-up fleet, answered by the portal's own functions
(monitor_server/test_ui_fleet.py --answers). The portal's pages are handed to the browser as they are: no server, no address.
The app is the BUILT frontend on a port of its own, so the running app is never reached.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_fleet_first.py [--shots FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import socket
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ui_server as U                                                  # noqa: E402
from calm_fixture import INDICES, MARKET                               # noqa: E402
from dash_fixture import FLEET                                         # noqa: E402

A = json.loads(subprocess.run([sys.executable, "-B", os.path.join(HERE, "..", "..", "monitor_server", "test_ui_fleet.py"), "--answers"],
                              check=True, capture_output=True, text=True).stdout)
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
SET.write_text(json.dumps({"dashboard_layout": "modern", "theme": "dark", "pages": {"fleet": True}}))
U.LICENSE.update(ui_level="admin", strategies=["*"])
fails, N = [], [0]
WEB = "http://portal.test"
OVER = "document.documentElement.scrollWidth - document.documentElement.clientWidth"


def check(tc, cond, msg):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}")
    if not cond:
        fails.append(tc)


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=True)


def page(b, w):
    ctx = b.new_context(viewport={"width": w, "height": 844 if w < 700 else 900}, timezone_id="Asia/Kolkata", is_mobile=w < 700, has_touch=w < 700)
    pg = ctx.new_page()
    pg.clock.set_fixed_time("2026-11-17T13:05:00+05:30")
    return pg


def portal(b, w, at, seen):
    """One of the portal's pages; what the browser asks for next is noted in `seen`."""
    pg = page(b, w)
    names = {"/": "home", "/alerts": "alerts", "/trades": "legs", "/day": "day", "/machine/KEY-HOME": "machine", "/quiet": "quiet"}

    def answer(route):
        u, web = urlsplit(route.request.url), A["web"]
        if u.path == "/static/app.css" or u.path == "/static/app.js":
            return route.fulfill(content_type="text/css" if u.path.endswith("css") else "text/javascript", body=web[u.path[-3:].strip(".")])
        if u.path.startswith("/static/") or "sounds" in u.path:
            return route.fulfill(status=404, body="")
        if route.request.resource_type == "document":
            seen.append((route.request.method, u.path + (f"?{u.query}" if u.query else ""), route.request.post_data or ""))
        if u.path not in names:
            return route.fulfill(content_type="text/html", body="<p>answered</p>")
        return route.fulfill(content_type="text/html; charset=utf-8", body=web[names[u.path]])
    pg.route(f"{WEB}/**", answer)
    pg.goto(WEB + at, wait_until="load")
    return pg


def reply(body):
    return lambda route: route.fulfill(json=body)


def app(b, w, at):
    pg = page(b, w)

    def fleet(route):
        rel = urlsplit(route.request.url).path.split("/api/fleet-view/")[1]
        data = {"data": A["attn"], "view/trades": A["legs"], "view/machine": A["priced"], "view/alerts": A["alerts"], "view/day": A["range"], "view/support": A["support"]}.get(rel)
        route.fulfill(json={"ok": True, "signed_in": True, "username": "demo", "portal": WEB, "fetched_at": A["now"], "data": data} if data else {"ok": False, "signed_in": True})
    for url, body in (("**/api/fleet/today", FLEET), ("**/api/fleet/indices", INDICES), ("**/market_indices", MARKET),
                      ("**/positions/today*", {"open": [], "closed": []}), ("**/paper_trades", {"open": [], "closed": []}),
                      ("**/system/license", dict(U.LICENSE, status="VALID", valid=True))):
        pg.route(url, reply(body))
    pg.route("**/api/fleet-view/**", fleet)
    pg.goto(f"http://preview.test:{PORT}/#{at}", wait_until="domcontentloaded")
    return pg


SEEN = """s => { const e = [...document.querySelectorAll(s)].filter(x => x.getClientRects().length); return e.map(x => { const r = x.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom, x.textContent.trim()]; }); }"""

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])

    print("The Fleet Monitor's website")
    over, out = {}, {}
    for w in (320, 390, 768, 901, 1001, 1440):
        for at in ("/", "/alerts", "/trades", "/day", "/machine/KEY-HOME"):
            pg = portal(b, w, at, [])
            pg.wait_for_timeout(150)
            if pg.evaluate(OVER) > 0:
                over[f"{at} {w}"] = pg.evaluate(OVER)
            btn = [r for r in pg.evaluate(SEEN, "form[action='/logout'] button, a[href='/logout']")]
            if not (btn and 0 <= btn[0][0] and btn[0][2] <= w and btn[0][3] < 160):
                out[f"{at} {w}"] = btn
            if w in (390, 1440):
                shot(pg, f"web{at.replace('/', '-')}-{w}")
            pg.context.close()
    check("TC-UIFLT-0041", not over, f"no page is wider than the screen, from 320 to 1440 points wide {over or ''}")
    check("TC-UIFLT-0042", not out, f"Log out is in the top bar and on screen at every width {out or ''}")

    seen = []
    pg = portal(b, 390, "/", seen)
    att, hero = pg.evaluate(SEEN, ".att"), pg.evaluate(SEEN, "[data-testid=fleet-hero]")
    got = pg.evaluate(SEEN, "form[action$='/ack'] button")
    check("TC-UIFLT-0043", bool(att and hero) and att[0][3] <= hero[0][1] + 1 and got and all(r[3] - r[1] >= 44 for r in got),
          "on a phone what needs you stands above the total, its buttons at least 44 points tall")
    pg.locator("form[action$='/ack'] button", has_text="Got it").first.click()
    pg.wait_for_url("**/ack")
    post = [s for s in seen if s[0] == "POST"]
    check("TC-UIFLT-0044", len(post) == 1 and post[0][1] == "/alerts/41/ack" and parse_qs(post[0][2])["back"] == ["/"], f"one press on Got it sends that alert, and says to come back to this page {post}")
    pg.context.close()
    pg = portal(b, 390, "/quiet", [])
    t = pg.evaluate("document.querySelector('main').innerText")
    check("TC-UIFLT-0045", "Nothing needs you" in t and "needs attention" not in t.lower(), "with nothing to see one quiet line says so")
    pg.context.close()

    seen = []
    pg = portal(b, 1440, "/alerts?days=7", seen)
    show = pg.evaluate(SEEN, "form.filters button")
    pg.select_option("form.filters select[name=device]", "KEY-HOME")
    pg.wait_for_url("**/alerts?device=KEY-HOME*")
    check("TC-UIFLT-0046", not show and len(seen) == 2, f"a filter applies when it is changed, without a Show button {show} {seen}")
    pg.context.close()

    print("The app's Fleet page")
    over = {}
    for w in (390, 1440):
        for at, box in (("/fleet", "[data-testid=fleet-hero]"), ("/fleet?v=trades", "[data-testid=fleet-trade-rows]"), ("/fleet?v=machine&key=KEY-HOME", "[data-testid=fleet-machine-positions]"),
                        ("/fleet?v=alerts", "[data-testid=fleet-alert-rows]"), ("/fleet?v=support&key=KEY-HOME&tab=health", "[data-testid=sup-points]"),
                        ("/fleet?v=day&from=2026-11-16&to=2026-11-17", "[data-testid=fleet-day-rows]")):
            pg = app(b, w, at)
            pg.wait_for_selector(box, timeout=30000)
            pg.wait_for_timeout(300)
            if pg.evaluate(OVER) > 0:
                over[f"{at} {w}"] = pg.evaluate(OVER)
            shot(pg, f"app-{at.split('v=')[-1].split('&')[0].strip('/')}-{w}")
            if at == "/fleet":
                att, hero = pg.evaluate(SEEN, "[data-testid=fleet-attention]"), pg.evaluate(SEEN, "[data-testid=fleet-hero]")
                small = [r for r in pg.evaluate(SEEN, "[data-testid=fleet-attention-row] button") if r[3] - r[1] < 44] if w == 390 else []
                check("TC-UIFLT-0047", bool(att and hero) and (att[0][3] <= hero[0][1] + 1) == (w == 390) and not small,
                      f"{w}: what needs you is " + ("above the total, with buttons for a thumb" if w == 390 else "under the total, as before"))
            if "trades" in at or "machine" in at:
                t = " ".join(pg.locator(box).inner_text().split())
                check("TC-UIFLT-0048", "Sold 25,050 CE 24 Nov" in t and "Timberwolf" in t and "TMA_V2" not in t and "NIFTY26N" not in t, f"{at} {w}: code names and contracts in words")
            pg.context.close()
    check("TC-UIFLT-0049", not over, f"no view is wider than the screen on a phone or a computer {over or ''}")
    b.close()

print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed")
sys.exit(1 if fails else 0)
