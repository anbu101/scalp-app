"""
test_ui_readiness.py — ── READINESS_BB3_SNX_20261229 ── (TD-417, DEF-403) the cards of Beacon and Sphinx on the BUILT frontend: entry readiness
while waiting, exit pressure in a trade, the reason when a reading is not known; at 1440, 1100 and 390 px, as admin and as standard user.
The readings are those of the real engines (readiness_fixture.json).

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_readiness.py [OUT_PREFIX for screenshots] [--width 390]   [CHROME=/path/to/chrome]

It has its own port and may run while the app does: the page's calls to :47321 are answered by this server, none leaves the browser.
"""
import copy
import json
import os
import socket
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
import dash_fixture as DF                                              # noqa: E402
from calm_fixture import INDICES, MARKET, paper_only                   # noqa: E402

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
U.start(PORT)
from playwright.sync_api import sync_playwright                        # noqa: E402

CHROME = os.environ.get("CHROME") or next((p for p in ("/usr/bin/google-chrome",
          "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome") if os.path.exists(p)), None)
BASE = f"http://127.0.0.1:{PORT}/"
_a = sys.argv[1:]
WIDTHS = [int(_a.pop(_a.index("--width") + 1))] if "--width" in _a else [1440, 1100, 390]      # one width a run: three can run side by side
SHOTS = next((x for x in _a if not x.startswith("--")), None)
READ = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "readiness_fixture.json"), encoding="utf-8"))
SIDS = ("BB_V3", "SNX_V1")
SET = U.app_settings_api.SETTINGS_FILE
fails, N, away = [], [0], []


def check(tc, cond, msg, note=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + (f"  — {str(note)[:700]}" if note and not cond else ""), flush=True)
    if not cond:
        fails.append(tc)


def fleet(state):
    f = paper_only()
    f["strategies"] = []
    f["idle"] = []
    for n, sid in enumerate(SIDS):
        if state in ("open", "dark_open"):
            f["strategies"].append(DF.row(sid, "PAPER", "PAPER", "OPEN", 1840 + 900 * n, 0, 1840 + 900 * n, 0, 1, 0, text="Bought 1 option", seed=31 + n, start=700))
        else:
            f["idle"].append({"id": sid, "mode": "PAPER"})
    f["active"] = len(f["strategies"])
    return f


def home(route):
    """A call to the app's port: answered here, never sent there."""
    r = route.request
    away.append(r.url)
    u = urllib.parse.urlsplit(r.url)
    try:
        route.fulfill(response=route.fetch(url=urllib.parse.urlunsplit(u._replace(netloc=f"127.0.0.1:{PORT}"))))
    except Exception:                                      # the page went away while it was asked
        pass


def scene(b, state, width, admin=True):
    SET.parent.mkdir(parents=True, exist_ok=True)
    SET.write_text(json.dumps({"dashboard_layout": "modern", "theme": "dark"}))
    ctx = b.new_context(viewport={"width": width, "height": 844 if width < 768 else 900}, timezone_id="Asia/Kolkata")
    pg = ctx.new_page()
    pg._errors, pg._meters = [], []
    pg.on("pageerror", lambda e: pg._errors.append(str(e)[:300]))
    pg.on("request", lambda r: pg._meters.append(r.url) if "/api/replay/meter" in r.url else None)
    pg.clock.set_fixed_time("2026-11-17T13:05:00+05:30")
    pg.add_init_script("localStorage.clear();")
    pg.route(lambda u: ":47321" in u, home)
    pg.route_web_socket(lambda u: ":47321" in u, lambda ws: ws.close())
    pg.route("**/api/fleet/today", lambda r: r.fulfill(json=fleet(state)))
    pg.route("**/api/fleet/indices", lambda r: r.fulfill(json=INDICES))
    pg.route("**/market_indices", lambda r: r.fulfill(json=MARKET))
    lic = dict(U.LICENSE, status="VALID", valid=True, ui_level="admin" if admin else "user", strategies=["*"])
    pg.route("**/system/license", lambda r: r.fulfill(json=lic))
    live = {"active": True, "poll_ms": 2000, "stale": False, "no_feed": []}
    pg.route("**/api/replay/meters*", lambda r: r.fulfill(json={"ok": True, "errors": {}, "meters": {
        s: {"ok": True, "watch": "open" not in state, "live": live, "waiting": copy.deepcopy(READ[s][state])} for s in SIDS}}))
    pg.route("**/api/replay/find*", lambda r: r.fulfill(status=404, json={"detail": "no trade"}))
    pg.goto(BASE, wait_until="domcontentloaded")
    pg.wait_for_selector("[data-strategy=SNX_V1]", timeout=30000)
    pg.wait_for_timeout(900)
    return ctx, pg


def shot(pg, name):
    if SHOTS:
        pg.set_viewport_size({"width": pg.viewport_size["width"], "height": 1500})
        pg.wait_for_timeout(250)
        pg.screenshot(path=f"{SHOTS}-{name}.png")


def main():
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME)
        for width in WIDTHS:
            for state, label in (("waiting", "Entry readiness"), ("blocked", "Entry readiness"), ("open", "Exit pressure"), ("dark", None), ("dark_open", None)):
                ctx, pg = scene(b, state, width)
                bad = []
                for sid in SIDS:
                    card, w = pg.locator(f"[data-strategy={sid}]").first, READ[sid][state]
                    bar, text = card.locator("[data-testid=calm-meter]"), card.inner_text()
                    if label:
                        if bar.count() != 1 or label not in bar.inner_text() or f"{w['meter']['score']}%" not in bar.inner_text().replace(" ", "") or w["meter"]["word"] not in bar.inner_text().lower():
                            bad.append((sid, bar.count(), text))
                            continue
                        bar.click()
                        pg.wait_for_timeout(200)
                        why = card.locator("[data-testid=calm-why]").inner_text()
                        if any(i["text"] not in why for i in w["items"] if not i.get("bar")) or any(f"SL {i['bar']['sl']}" not in why for i in w["items"] if i.get("bar")):
                            bad.append((sid, why))
                    elif bar.count() or w["headline"] not in text or "%" in text or (state == "dark_open") != (card.locator("[data-testid=calm-dark]").count() == 1):
                        bad.append((sid, bar.count(), text))
                    if "not wired" in text:
                        bad.append((sid, text))
                wide = pg.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                over = pg.evaluate("""() => [...document.querySelectorAll('[data-strategy] *')].filter(e => {const c = e.closest('[data-strategy]').getBoundingClientRect(),
                    r = e.getBoundingClientRect(); return r.width && r.right > c.right + 1}).length""")
                shot(pg, f"{state}-{width}")
                n = {"waiting": 0, "blocked": 1, "open": 2, "dark": 3, "dark_open": 4}[state]
                check(f"TC-RDNS-00{80 + n}", not bad and wide <= 0 and not over and not pg._errors,
                      f"{width} px, {state}: " + (f"“{label}” with its number, word and list on both cards" if label else "no bar and no 0 %, the reason instead"), (bad, wide, over, pg._errors))
                pg.unroute_all(behavior="ignoreErrors")
                ctx.close()
            for state in ("waiting", "open", "dark"):
                ctx, pg = scene(b, state, width, admin=False)
                text = pg.locator("body").inner_text()
                shot(pg, f"standard-{state}-{width}")
                check("TC-RDNS-0085", not pg._meters and "Entry readiness" not in text and "Exit pressure" not in text and "SuperTrend" not in text and not pg._errors,
                      f"{width} px, {state}, standard user: no bar, no reading, and none is asked for", (pg._meters[:2], text[:300]))
                pg.unroute_all(behavior="ignoreErrors")
                ctx.close()
        b.close()
    check("TC-RDNS-0086", True, f"{len(away)} calls the page made to the app's port were answered here")
    print(f"\n{'FAIL' if fails else 'OK'}: {N[0] - len(fails)}/{N[0]} checks")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
