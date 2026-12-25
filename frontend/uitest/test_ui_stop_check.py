"""
test_ui_stop_check.py — STOP_AUDIT_20261224 (TD-342): the stop check in the Dashboard's broker check.
Real browser, BUILT frontend, made-up findings. Served on a port of its own, as test_ui_car.py does: the
browser is told to send :47321 there and every other host nowhere, so a running Scalp app is never reached.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_stop_check.py [--shots PREFIX]   [CHROME=/path/to/chrome]
"""
import json
import os
import socket
import sys
from datetime import datetime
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
CLOCK = "2026-11-17T13:05:00+05:30"
NOW = int(datetime.fromisoformat(CLOCK).timestamp())
fails, N = [], [0]


def check(tc, cond, msg, detail=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + (f"  [{str(detail)[:400]}]" if not cond else ""))
    if not cond:
        fails.append(tc)


def recon(issues=(), qty=(), last=None, **kw):
    d = {"ok": True, "poll_s": 45, "last_run": {"ts": NOW - 20, "ok": 1}, "open_issues": list(qty), "value_issues": [],
         "recent_resolved": [], "ignores": [],
         "stop_check": {"every_min": 4, "last": last or {"ts": NOW - 145, "ok": True, "contracts": 3, "covered": 3}, "issues": list(issues)}}
    d.update(kw)
    return d


def finding(kind, sym, need=0, covered=0, who=None, **kw):
    return dict({"symbol": sym, "kind": kind, "need": need, "covered": covered, "who": who or {}, "gtts": [], "app_open": True,
                 "fired": None, "at": NOW - 600, "clear": None}, **kw)


THREE = [finding("NO_STOP", "NIFTY26N1724950PE", 195, who={"IC_V2": 195}),
         finding("PART_STOP", "NIFTY26N1725050CE", 325, 130, {"IC_V2": 195, "TMA_V2": 130}, clear=NOW - 145),
         finding("LOOSE_GTT", "NIFTY26N1725300CE", app_open=False)]
PART = {"ts": NOW - 145, "ok": True, "contracts": 4, "covered": 3}
QTY = [{"id": 1, "symbol": "NIFTY26N1724100PE", "kind": "QTY", "broker_qty": 65, "app_qty": 130, "ignored_qty": 0,
        "strategies": "{\"TSG_V1\": 130}", "confirmed_at": NOW - 900}]


def meters(route):
    ids = [s for s in unquote(route.request.url.split("strategies=")[-1].split("&")[0]).split(",") if s]
    route.fulfill(json={"ok": True, "meters": {s: METERS[s] for s in ids if s in METERS}, "errors": {}})


def reply(body):
    return lambda route: route.fulfill(json=body)


def open_page(b, w, h, body, *, layout="modern", theme="dark", admin=True):
    SET.write_text(json.dumps({"dashboard_layout": layout, "theme": theme}))
    U.LICENSE.update(ui_level="admin" if admin else "standard", strategies=["*"])
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", device_scale_factor=2, has_touch=w < 500, is_mobile=w < 500)
    pg = ctx.new_page()
    pg.clock.set_fixed_time(CLOCK)
    pg.add_init_script("localStorage.setItem('scalp.strategyHost.focusId','TMA_V2');")
    for url, ans in (("**/api/fleet/today", FLEET), ("**/api/fleet/indices", INDICES), ("**/market_indices", MARKET),
                     ("**/positions/today*", {"open": [], "closed": []}), ("**/paper_trades", {"open": [], "closed": []}),
                     ("**/system/license", dict(U.LICENSE, status="VALID", valid=True))):
        pg.route(url, reply(ans))
    pg.route("**/api/recon/status", lambda r: r.fulfill(json=body) if admin else r.fulfill(status=403, json={"detail": "admin only"}))
    pg.route("**/api/replay/meters*", meters)
    pg.route("**/api/replay/find*", lambda r: r.fulfill(status=404, json={"detail": "no trade"}))
    pg.goto(f"http://preview.test:{PORT}/", wait_until="domcontentloaded")
    pg.wait_for_selector("nav a", timeout=60000)
    pg.wait_for_timeout(1500)
    return pg


CARD = "section[aria-label='Broker check']"
WIDE = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
OUT = """s => { const c = document.querySelector(s).getBoundingClientRect();
  return [...document.querySelectorAll(s + ' *')].filter(e => { const r = e.getBoundingClientRect(); return r.width && (r.right > c.right + 1 || r.left < c.left - 1); }).length; }"""


def shot(pg, name):
    if SHOTS:
        pg.screenshot(path=f"{SHOTS}{name}.png")


def badge(pg):   # ── UI_ONE_LOOK_20261225 ── the words of the badge and the card
    b = pg.locator("button[aria-expanded]").filter(has_text="Stops:").or_(pg.locator("button[aria-expanded]").filter(has_text="Zerodha"))
    return b.first.inner_text().strip() if b.count() else ""


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])

    print("Three findings")
    for layout in ("modern", "classic"):
        for w, h, theme in ((1440, 900, "dark"), (1440, 900, "light"), (390, 844, "dark"), (390, 844, "light")):
            pg = open_page(b, w, h, recon(THREE, last=PART), layout=layout, theme=theme)
            t = pg.locator(CARD).inner_text() if pg.locator(CARD).count() else ""
            check("TC-SAUD-0201", badge(pg) == "Stops: 3 to check" and "3 items to check at Zerodha" in t,
                  f"{layout} {theme} {w}: the badge counts them and the card opens by itself", (badge(pg), t))
            check("TC-SAUD-0202", all(x in t for x in ("No stop", "NIFTY26N1724950PE", "Sold 195 (", "no active stop at Zerodha",
                                                      "Stop too small", "Sold 325 (", "cover only 130", "Loose stop", "Nobody holds this contract",
                                                      "opens a new position", "Since 12:55:00", "Looks fixed; the next check confirms it.")),
                  f"{layout} {theme} {w}: each says what is wrong, on which contract, since when and what to do, without a hover", t)
            check("TC-SAUD-0203", pg.evaluate(WIDE) <= 0 and pg.evaluate(OUT, CARD) == 0, f"{layout} {theme} {w}: nothing is cut off or wider than the screen",
                  (pg.evaluate(WIDE), pg.evaluate(OUT, CARD)))
            pg.locator(CARD).scroll_into_view_if_needed()
            shot(pg, f"{layout}-{theme}-{w}")
            pg.context.close()

    print("With other mismatches, and when all is well")
    pg = open_page(b, 1440, 900, recon(THREE[:1], QTY))
    check("TC-SAUD-0204", badge(pg) == "Zerodha: 2 to check" and pg.locator("[data-testid=stop-issue]").count() == 1
          and "Quantities differ" in pg.locator(CARD).inner_text(), "a stop finding and a position mismatch stand in one card", badge(pg))
    pg.context.close()
    pg = open_page(b, 1440, 900, recon(qty=QTY))
    check("TC-SAUD-0204", badge(pg) == "Zerodha: 1 difference" and "1 item differs from Zerodha" in pg.locator(CARD).inner_text(),
          "a difference in the position alone", badge(pg))
    pg.context.close()
    for name, body, line in (("ok", recon(), "Stops at Zerodha: 3 of 3 sold contracts covered · checked 13:02:35"),
                             ("none", recon(last={"ts": NOW - 145, "ok": True, "contracts": 0, "covered": 0}), "Stops at Zerodha: none needed now · checked 13:02:35"),
                             ("failed", recon(last={"ts": NOW - 145, "ok": False, "error": "Zerodha could not be read"}),
                              "Stops could not be checked at 13:02:35: Zerodha could not be read"),
                             ("yesterday", recon(last={"ts": NOW - 86400, "ok": True, "contracts": 3, "covered": 3}), None),
                             ("an app without it", {k: v for k, v in recon().items() if k != "stop_check"}, None)):
        pg = open_page(b, 390 if name == "ok" else 1440, 844, body)
        first = pg.locator(CARD).count()
        pg.locator("button[aria-expanded]").filter(has_text="Matches Zerodha").first.click()
        pg.wait_for_timeout(300)
        got = pg.locator("[data-testid=stop-line]").inner_text() if pg.locator("[data-testid=stop-line]").count() else None
        check("TC-SAUD-0205", first == 0 and got == line, f"nothing to report ({name}): no card, and opened it says when the stops were checked", got)
        if name == "ok":
            shot(pg, "all-well-390")
        pg.context.close()
    pg = open_page(b, 1440, 900, recon(THREE), admin=False)
    check("TC-SAUD-0206", badge(pg) == "" and not pg.locator(CARD).count(), "a standard user sees no broker check (the alert reaches the bell)", badge(pg))
    pg.context.close()
    b.close()

print(f"\n{N[0] - len(fails)}/{N[0]} checks passed")
sys.exit(1 if fails else 0)
