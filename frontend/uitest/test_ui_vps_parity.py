"""
test_ui_vps_parity.py — VPS_PARITY_20261229 (TD-424): Backtest, Parity with the days of another computer beside this Mac's. Real
browser, BUILT frontend; the answers of the backend are fixed here. It may run while Scalp is open: the page is served on a
port of its own.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_vps_parity.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
"""
import os
import socket
import sys
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
SHOTS = os.environ.get("SHOTS") or (sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else "")
CHROME = os.environ.get("CHROME") or next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",) if os.path.exists(c)), None)
fails, N = [], [0]
MID, D = "a1b2c3d4e5f60718", "2026-12-29"
NAMES = [("TMA_V2", "Timberwolf"), ("IC_V4", "Icefield"), ("TSG_V2", "Tigris 2"), ("SNX_V1", "Sphinx"), ("BB_V3", "Beacon")]
STRAT = [{"id": a, "name": b} for a, b in NAMES]
ONE = lambda sid, line, book, ok=True, pending=False: {"strategy_id": sid, "name": dict(NAMES)[sid], "book": book, "ok": ok, "verdict": None, "line": line, "ran_at": 1798543000, "source": "daily", "pending": pending}   # noqa: E731
VPS = [ONE("TMA_V2", "Timberwolf (live) ✓ 2/2", "LIVE"), ONE("IC_V4", "Icefield (live) ✗ 6 extra", "LIVE"), ONE("TSG_V2", "Tigris 2 (live) ⚠ 2 strike ties at the cap", "LIVE"),
       ONE("SNX_V1", "Sphinx (live) — not compared yet", "LIVE", False, True), ONE("BB_V3", "Beacon (live) — not compared yet", "LIVE", False, True)]
MAC = [ONE("SNX_V1", "Sphinx ✓ 3/3", "PAPER")]
WAIT = {"ok": False, "pending": True, "strategy_id": "SNX_V1", "name": "Sphinx", "day": D, "book": "LIVE", "error": "Cannot be compared yet: the BankNifty candles of 29 Dec are not on this computer"}
LEG = lambda s, a, b: {"symbol": s, "side": "BUY", "type": s[-2:], "qty": 20, "entry": 701.8, "exit": 758.65, "entry_hhmm": a, "exit_hhmm": b, "entry_day": D, "reason": "TIME"}   # noqa: E731
DIFF = {"ok": True, "strategy_id": "IC_V4", "name": "Icefield", "day": D, "book": "LIVE", "took_s": 1.2, "notes": [], "replayed_from": D,
        "summary": {"verdict": "trades differ", "matched": 0, "diff_strike": 0, "missed": 1, "extra": 1, "same_minute": 0, "paired": 0, "bt_pnl": 100, "app_pnl": 200},
        "rows": [{"status": "MISSED", "bt": LEG("SENSEX26DEC82500PE", "13:03", "15:11"), "app": None, "bt_pnl": 100},
                 {"status": "EXTRA", "bt": None, "app": LEG("SENSEX26DEC82700PE", "12:16", "15:11"), "app_pnl": 200},
                 {"status": "DIFF_STRIKE", "bt": LEG("NIFTY26DEC25550CE", "12:43", "13:30"), "app": LEG("NIFTY26DEC25600CE", "12:43", "13:30"), "bt_pnl": 1, "app_pnl": 2,      # ── ENTRY_ON_TIME_20270101 ──
                  "cap_tie": {"tie": "blocked", "text": "the app would have taken NIFTY26DEC25550CE too (₹115.90, cap ₹120), but it was not free on the account (another trade or an old stop order in it): it took the next strike"}}]}
DIFF["summary"].update(diff_strike=1, cap_blocked=1)
WIDE = """() => [...document.querySelectorAll('[aria-label="Whose trades"], [aria-label="Whose trades"] button')].filter(e => e.getBoundingClientRect().right > innerWidth + 1).length"""


def check(tc, ok, name, note=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  — {str(note)[:500]}" if note and not ok else ""))
    if not ok:
        fails.append(tc)


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, f"{name}.png"), full_page=True)


def open_page(b, w, h, theme, machines=True, level="admin"):
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata")
    pg = ctx.new_page()
    pg.set_default_timeout(8000)
    pg.errors, pg.asked, pg.posts = [], [], []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}');")
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level=level)))
    pg.route("**/api/app/settings", lambda r: r.fulfill(json={"theme": theme, "settings": {"pages": {"backtest": True}}, "pages": {"backtest": True}}))

    def parity(r):
        u = urlparse(r.request.url)
        what, other = u.path.rsplit("/", 1)[1], bool(parse_qs(u.query).get("machine"))
        pg.asked.append((what, other))
        if level != "admin":
            return r.fulfill(status=403, json={"detail": "Forbidden"})
        if what == "history":
            return r.fulfill(json={"ok": True, "strategies": STRAT, "machines": [{"id": MID, "label": "Dhivakar VPS"}] if machines else [],
                                   "days": [{"day": D, "results": VPS if other else MAC}]})
        if what == "days":
            return r.fulfill(json={"ok": True, "strategies": STRAT, "days": [{"day": D, "quality": "copied" if other else "clean", "configs": 5}]})
        if what == "run":
            pg.posts.append(r.request.post_data_json)
        return r.fulfill(json=WAIT if parse_qs(u.query).get("strategy_id") == ["SNX_V1"] else DIFF)
    pg.route("**/api/parity/**", parity)
    pg.goto("http://preview.test:47321/#/backtest")
    return pg


def parity_tab(pg):
    pg.get_by_role("button", name="Parity", exact=True).first.click(timeout=15000)


def main():
    from playwright.sync_api import sync_playwright
    U.start(PORT)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
            f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        for w, h, theme in ((1440, 1000, "dark"), (1100, 900, "light"), (390, 844, "dark")):
            pg = open_page(b, w, h, theme)
            parity_tab(pg)
            pick = pg.get_by_role("group", name="Whose trades")
            pick.wait_for(timeout=15000)
            t = pick.inner_text().split("\n")
            check("TC-PAR-0237", [x for x in t if x] == ["This Mac", "Dhivakar VPS"] and pick.locator("[aria-pressed=true]").inner_text() == "This Mac" and pg.get_by_text("✓ 3/3").count() == 1,
                  f"{w}px: the page opens on this Mac's days, with the other computer beside it", t)
            pick.get_by_text("Dhivakar VPS").click()
            wait = pg.get_by_role("button", name="not compared yet").first
            wait.wait_for()
            check("TC-PAR-0237", pg.get_by_text("6 extra").count() == 1 and pg.get_by_text("✓ 3/3").count() == 0 and pg.get_by_text("Daily results of Dhivakar VPS").count() == 1,
                  f"{w}px: choosing it shows its days only")
            red = pg.get_by_role("button", name="6 extra").evaluate("e => getComputedStyle(e).color")
            grey = wait.evaluate("e => getComputedStyle(e).color")
            wait.click()
            say = pg.get_by_text("Cannot be compared yet")
            say.wait_for()
            check("TC-PAR-0238", grey != red and say.evaluate("e => getComputedStyle(e).color") != red and "not on this computer. It is compared by itself when they are here." in say.inner_text(),
                  f"{w}px: a day still waiting for candles is not in the colour of a difference, and says what is missing", (grey, red, say.inner_text()))
            shot(pg, f"wait-{w}-{theme}")
            pg.get_by_role("button", name="6 extra").click()
            pg.get_by_text("Dhivakar VPS (live)").wait_for()
            check("TC-PAR-0238", pg.get_by_text("App (live)").count() == 0 and pg.get_by_text("Missed by Dhivakar VPS").count() == 1, f"{w}px: a comparison names the other computer, not \"App\"")
            check("TC-PAR-0247", pg.get_by_text("Different strike · not free").count() == 1 and pg.get_by_text("but it was not free on the account").count() == 1
                  and "1 strike not free" in pg.inner_text("body"), f"{w}px: a strike the account guard left out is named, with its reason under it")
            shot(pg, f"result-{w}-{theme}")
            check("TC-PAR-0237", pg.evaluate(WIDE) == 0 and not pg.errors, f"{w}px: the choice fits, no error on the page", pg.errors)
            if w == 1440:
                pg.get_by_role("button", name="Compare", exact=True).click()
                pg.wait_for_timeout(300)
                pick.get_by_text("This Mac").click()
                pg.get_by_text("✓ 3/3").wait_for()
                pg.get_by_role("button", name="Compare", exact=True).click()
                pg.get_by_text("App (live)").wait_for()
                check("TC-PAR-0237", [x.get("machine") for x in pg.posts] == [MID, None] and pg.posts[0]["day"] == D, "Compare asks for the chosen computer, and for this Mac's own when it is chosen", pg.posts)
            pg.context.close()
        pg = open_page(b, 1440, 1000, "dark", machines=False)
        parity_tab(pg)
        pg.get_by_text("✓ 3/3").wait_for(timeout=15000)
        check("TC-PAR-0237", pg.get_by_role("group", name="Whose trades").count() == 0 and not any(o for _, o in pg.asked), "without a copy of another computer the page is as before")
        pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed")
    sys.exit(1 if fails else 0)


main()
