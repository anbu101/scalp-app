"""
test_ui_payoff.py — PAYOFF_20261224 (TD-346): the Payoff card at the end of the Dashboard. Real browser, BUILT
frontend, answers worked out by the real maths on made-up positions (payoff_fixture.py). Like test_ui_car.py it
serves the page on a port of its own and sends the browser's :47321 there and every other host nowhere, so it may
run while Scalp is open.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_payoff.py [--shots FOLDER]   [CHROME=/path/to/chrome]
"""
import copy
import json
import os
import socket
import sys
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
import payoff_fixture as PF                                            # noqa: E402
from calm_fixture import INDICES, MARKET, METERS                       # noqa: E402
from dash_fixture import FLEET as DAY                                  # noqa: E402

# the shared scene leaves out a figure the real feed sends (fleet_today_routes._totals): each book's open legs
FLEET = copy.deepcopy(DAY)
FLEET["totals"]["LIVE"]["open_legs"], FLEET["totals"]["PAPER"]["open_legs"] = PF.LIVE["legs"], PF.PAPER["legs"]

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


ASKED = []


def open_page(b, w, h, theme="dark", admin=True, fleet=FLEET, answer=None, phone=False, folded=False, clock=False):
    SET.write_text(json.dumps({"dashboard_layout": "modern", "theme": theme}))
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", device_scale_factor=2, has_touch=phone, is_mobile=phone)
    pg = ctx.new_page()
    (pg.clock.install if clock else pg.clock.set_fixed_time)(**{"time": "2026-11-17T13:05:00+05:30"})
    pg.add_init_script("localStorage.setItem('scalp.strategyHost.focusId','TMA_V2');" + ("localStorage.setItem('scalp.dashboard.payoffOpen','0');" if folded else ""))
    lic = dict(U.LICENSE, ui_level="admin" if admin else "user", strategies=["*"], status="VALID", valid=True)
    for url, body in (("**/api/fleet/today", fleet), ("**/api/fleet/indices", INDICES), ("**/market_indices", MARKET), ("**/positions/today*", {"open": [], "closed": []}),
                      ("**/paper_trades", {"open": [], "closed": []}), ("**/system/license", lic)):
        pg.route(url, reply(body))
    pg.route("**/api/replay/meters*", meters)
    pg.route("**/api/replay/find*", lambda r: r.fulfill(status=404, json={"detail": "no trade"}))
    ans = PF.answer(PF.LIVE, PF.PAPER, admin) if answer is None else answer

    def payoff(route):
        ASKED.append(1)
        if callable(ans):
            return ans(route)
        route.fulfill(json=ans)
    pg.route("**/api/fleet/payoff", payoff)
    pg.goto(f"http://preview.test:{PORT}/#/", wait_until="domcontentloaded")
    pg.wait_for_selector("[data-testid=calm-strategies]", timeout=30000)
    pg.wait_for_timeout(500)
    return pg


def card(pg):
    pg.wait_for_selector("[data-testid=payoff-card]", timeout=10000)
    for _ in range(2):                                # twice: it asks once it is on the screen, and is taller once it is drawn
        pg.evaluate("document.querySelector('[data-testid=payoff-card]').scrollIntoView({block:'start'})")
        pg.wait_for_selector("[data-payoff=expiry]", timeout=10000)
    pg.wait_for_timeout(300)


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.locator("[data-testid=payoff-card]").screenshot(path=os.path.join(SHOTS, f"payoff-{name}.png"))


def figures(pg):
    return pg.evaluate("[...document.querySelectorAll('[data-payoff-figure]')].map(e => e.innerText)"), pg.inner_text("[data-testid=payoff-readout]").replace("\n", " ")


def x_of(pg, level, curve):
    """The screen x of a NIFTY level, from where the page drew NIFTY's own line."""
    g = pg.evaluate("(() => { const s = document.querySelector('[data-testid=payoff-chart] svg').getBoundingClientRect(), l = document.querySelector('[data-payoff=spot]'); return [s.left, s.width, +l.getAttribute('x1'), s.top, s.height]; })()")
    x0, x1 = curve[0][0], curve[-1][0]
    t = (PF.SPOT - x0) / (x1 - x0)
    gut = (g[2] - t * g[1]) / (1 - t)
    return g[0] + gut + (level - x0) / (x1 - x0) * (g[1] - gut), g[3] + g[4] / 2


# no two labels of the chart on each other, none outside the card
CLASH = """() => { const t = [...document.querySelectorAll('[data-testid=payoff-chart] text')].map(e => [e.textContent, e.getBoundingClientRect()]);
  const c = document.querySelector('[data-testid=payoff-card]').getBoundingClientRect(), bad = [];
  t.forEach(([a, p], i) => { if (p.left < c.left - 0.5 || p.right > c.right + 0.5) bad.push(a + ' outside');
    t.slice(i + 1).forEach(([b, q]) => { if (p.left < q.right - 1 && q.left < p.right - 1 && p.top < q.bottom - 3 && q.top < p.bottom - 3) bad.push(a + ' on ' + b); }); });
  return bad.join(', '); }"""
ORDER = "[...document.querySelector('[data-testid=calm-root] > div').children].filter(e => e.tagName === 'SECTION').map(e => e.getAttribute('data-testid'))"

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
    LC = PF.LIVE["curve"]

    print("Desktop, 1440")
    pg = open_page(b, 1440, 900)
    top = "[...document.querySelectorAll('[data-testid=calm-strategies], [data-testid=calm-focus]')].map(e => Math.round(e.getBoundingClientRect().top + scrollY))"
    before = pg.evaluate(top)
    card(pg)
    check("TC-PAYOFF-0026", pg.evaluate(ORDER)[-3:] == ["calm-strategies", "calm-focus", "payoff-card"], f"the card is the last block of the page: {pg.evaluate(ORDER)}")
    pg.click("[data-testid=payoff-toggle]")
    check("TC-PAYOFF-0026", pg.evaluate(top) == before and pg.query_selector("[data-testid=payoff-chart]") is None, "Hide folds it to its title; nothing above it moves")
    pg.click("[data-testid=payoff-toggle]")
    card(pg)
    s = pg.inner_text("[data-testid=payoff-summary]")
    check("TC-PAYOFF-0027", s == PF.LIVE["summary"] and s.startswith("At the 24 Nov expiry: best +₹"), f"the sentence: {s}")
    f0, t0 = figures(pg)
    here = PF.LIVE["here"]
    inr = PF.P._inr
    check("TC-PAYOFF-0027", f0 == [inr(here["expiry"]), inr(here["now"])] and "25,100 · now" in t0, f"untouched, the two figures are for NIFTY's level now: {t0}")
    shot(pg, "1440-dark")
    X, Y = x_of(pg, 25700, LC)
    pg.mouse.move(X, Y)
    pg.wait_for_timeout(100)
    f1, t1 = figures(pg)
    want = next(q for q in LC if q[0] == 25700.0)
    num = lambda t: float(t.replace("₹", "").replace(",", "").replace("−", "-").replace("+", ""))
    check("TC-PAYOFF-0028", abs(num(f1[0]) - want[1]) < 700 and abs(num(f1[1]) - want[2]) < 700 and f1 != f0 and ("25,69" in t1 or "25,70" in t1), f"the mouse at 25,700 reads the two lines there: {t1} (want {want})")
    check("TC-PAYOFF-0028", "Back to now" not in t1, "no 'Back to now' for a mouse: leaving the chart does it")
    shot(pg, "1440-dark-hover")
    pg.mouse.move(5, 5)
    pg.wait_for_timeout(100)
    check("TC-PAYOFF-0028", figures(pg)[0] == f0, "the mouse away: back to NIFTY's level now")
    check("TC-PAYOFF-0029", pg.evaluate(CLASH) == "", "no label on another one or outside the card" + pg.evaluate(CLASH))
    be = pg.evaluate("[...document.querySelectorAll('[data-payoff-be] text')].map(e => e.textContent)")
    check("TC-PAYOFF-0029", be == [PF.P._num(v) for v in PF.LIVE["break_even"]] and len(be) == 2, f"both break-evens are written on the chart: {be}")
    pg.click("[data-testid=payoff-legs]")
    t = pg.inner_text("[data-testid=payoff-card]")
    check("TC-PAYOFF-0030", "Sold 260" in t and "Icarus IC V2, Timberwolf TMA V2" in t, "the contract list: quantities added up, every strategy named (admin)")
    check("TC-PAYOFF-0043", "Most it can lose at that expiry: ₹" in t, "one expiry, capped both ways: the most it can lose")
    shot(pg, "1440-dark-contracts")
    pg.click("[data-payoff-book=PAPER]")
    pg.wait_for_timeout(200)
    t = pg.inner_text("[data-testid=payoff-card]")
    check("TC-PAYOFF-0031", "Paper · " in t and PF.PAPER["summary"] in t and PF.LIVE["summary"] not in t, "Paper has its own chart, never added to Live")
    check("TC-PAYOFF-0031", "has no last price" in t and "older price" in t and "Not included (only NIFTY options are): BANKNIFTY26NOV57000CE." in t, "legs without a price, old prices and other instruments are named")
    check("TC-PAYOFF-0029", pg.evaluate(CLASH) == "", "Paper: no label on another one or outside the card" + pg.evaluate(CLASH))
    check("TC-PAYOFF-0043", "Lowest at that expiry in this range: −₹" in t and "Most it can lose" not in t, "a later expiry in the chart: the lowest in this range, not 'the most it can lose'")
    shot(pg, "1440-dark-paper")
    pg.context.close()

    print("Themes")
    for th in ("light", "kolam", "arcade", "thalapathy", "terminal"):
        pg = open_page(b, 1440, 900, theme=th)
        card(pg)
        got = pg.evaluate("document.documentElement.getAttribute('data-theme')")
        check("TC-PAYOFF-0029", got == th and pg.evaluate(CLASH) == "", f"{th}: drawn, no label on another one")
        shot(pg, f"1440-{th}")
        pg.context.close()

    print("Phone, 390")
    for th in ("dark", "light"):
        pg = open_page(b, 390, 844, theme=th, phone=True)
        card(pg)
        over = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("TC-PAYOFF-0032", over <= 0 and pg.evaluate(CLASH) == "", f"{th}: nothing wider than the screen, no label on another one" + pg.evaluate(CLASH))
        shot(pg, f"390-{th}")
        if th == "light":
            pg.context.close()
            continue
        X, Y = x_of(pg, 24500, LC)
        pg.touchscreen.tap(X, Y)
        pg.wait_for_timeout(200)
        f2, t2 = figures(pg)
        check("TC-PAYOFF-0032", f2 != f0 and ("NIFTY at 24,49" in t2 or "NIFTY at 24,50" in t2) and "−2.4%" in t2 and "Back to now" in t2, f"a tap reads the lines there and stays: {t2}")
        shot(pg, "390-dark-tap")
        pg.tap("[data-testid=payoff-reset]")
        pg.wait_for_timeout(100)
        check("TC-PAYOFF-0032", figures(pg)[0] == f0, "'Back to now' returns to NIFTY's level now")
        pg.tap("[data-testid=payoff-legs]")
        pg.tap("[data-payoff-book=PAPER]")
        pg.wait_for_timeout(200)
        pg.tap("[data-testid=payoff-legs]")
        over = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("TC-PAYOFF-0032", over <= 0 and pg.evaluate(CLASH) == "", "Paper with its list open: nothing wider than the screen, no label cut" + pg.evaluate(CLASH))
        shot(pg, "390-dark-paper-contracts")
        pg.evaluate("scrollTo(0, document.body.scrollHeight)")
        pg.wait_for_timeout(200)
        end = pg.evaluate("(() => { const r = document.querySelector('[data-testid=payoff-card]').getBoundingClientRect(), n = [...document.querySelectorAll('nav')].map(e => e.getBoundingClientRect()).filter(q => q.top > 400); return [r.bottom, Math.min(innerHeight, ...n.map(q => q.top))]; })()")
        check("TC-PAYOFF-0032", end[0] <= end[1] + 0.5, f"scrolled to the end, the card's last line is clear of the bottom bar {end}")
        pg.context.close()

    print("When it shows, and when it asks")
    flat = copy.deepcopy(FLEET)
    for k in ("LIVE", "PAPER"):
        flat["totals"][k]["open_legs"] = 0
    pg = open_page(b, 1440, 900, fleet=flat)
    check("TC-PAYOFF-0033", pg.query_selector("[data-testid=payoff-card]") is None, "no open leg in any book: no card")
    pg.context.close()
    only = copy.deepcopy(FLEET)
    only["totals"]["LIVE"]["open_legs"] = 0
    pg = open_page(b, 1440, 900, fleet=only)
    card(pg)
    check("TC-PAYOFF-0033", pg.get_attribute("[data-testid=payoff-card]", "data-book") == "PAPER" and pg.query_selector("[data-payoff-book]") is None, "open legs in Paper only: Paper's chart, no Live / Paper switch")
    pg.click("[data-filter=LIVE]")
    pg.wait_for_timeout(200)
    check("TC-PAYOFF-0033", pg.query_selector("[data-testid=payoff-card]") is None, "the page set to Live, where nothing is open: no card")
    pg.context.close()
    ASKED.clear()
    pg = open_page(b, 1440, 700, clock=True)
    pg.clock.run_for(3000)
    away = len(ASKED)
    card(pg)
    steps = [len(ASKED)]
    for ms in (15000, 6000, 15000, 6000):              # one poll at a time: the reply is real, the clock is not
        pg.clock.run_for(ms)
        pg.wait_for_timeout(250)
        steps.append(len(ASKED))
    check("TC-PAYOFF-0034", away == 0 and steps == [1, 1, 2, 2, 3], f"asked for only once it is on the screen ({away} → {steps[0]}), then every 20 s, not sooner {steps}")
    pg.evaluate("scrollTo(0, 0)")
    pg.wait_for_timeout(200)
    n = len(ASKED)
    pg.clock.run_for(60000)
    pg.wait_for_timeout(200)
    check("TC-PAYOFF-0034", len(ASKED) - n <= 0, f"scrolled away: not asked for ({len(ASKED) - n})")
    pg.context.close()
    ASKED.clear()
    pg = open_page(b, 1440, 700, folded=True)
    pg.evaluate("scrollTo(0, document.body.scrollHeight)")
    pg.wait_for_timeout(500)
    check("TC-PAYOFF-0034", not ASKED and pg.inner_text("[data-testid=payoff-toggle]") == "Show", "folded, and remembered as folded: not asked for")
    pg.context.close()

    print("Trouble")
    pg = open_page(b, 1440, 900, answer={})
    pg.wait_for_selector("[data-testid=payoff-card]")
    pg.evaluate("document.querySelector('[data-testid=payoff-card]').scrollIntoView()")
    pg.wait_for_timeout(500)
    check("TC-PAYOFF-0035", "could not be read. Trying again." in pg.inner_text("[data-testid=payoff-card]"), "no usable answer: said in words, the page stays up")
    pg.context.close()
    turn = [PF.answer({"legs": 4, "counted": 4, "curve": [[25000, 1, 2], [25100, 1, 2]]}, None), PF.answer(PF.LIVE, None)]
    pg = open_page(b, 1440, 900, answer=lambda r: r.fulfill(json=turn.pop(0) if len(turn) > 1 else turn[0]), clock=True)
    pg.wait_for_selector("[data-testid=payoff-card]")
    pg.evaluate("document.querySelector('[data-testid=payoff-card]').scrollIntoView()")
    pg.wait_for_timeout(500)
    up = pg.query_selector("[data-testid=calm-strategies]") is not None
    check("TC-PAYOFF-0044", up and "The payoff could not be drawn." in pg.inner_text("[data-testid=payoff-card]"), "an answer the card cannot draw (a page left open over an update): only the card says so, the Dashboard stays")
    if up:
        pg.clock.run_for(21000)
        pg.wait_for_timeout(300)
        check("TC-PAYOFF-0044", pg.query_selector("[data-payoff=expiry]") is not None, "the next good answer is drawn again, with no reload")
    pg.context.close()
    nospot = PF.answer(PF.P.build(PF.CONDOR, None, PF.NOW), None)
    pg = open_page(b, 1440, 900, answer=nospot)
    pg.wait_for_selector("[data-testid=payoff-card]")
    pg.evaluate("document.querySelector('[data-testid=payoff-card]').scrollIntoView()")
    pg.wait_for_timeout(500)
    check("TC-PAYOFF-0035", "NIFTY's level is not known yet" in pg.inner_text("[data-testid=payoff-card]") and pg.query_selector("[data-testid=payoff-chart]") is None, "NIFTY's level not known: said in words, no chart")
    shot(pg, "1440-dark-no-nifty")
    pg.context.close()

    other = PF.answer(PF.book([], other=["BANKNIFTY26NOV57000CE"]), None)
    one = copy.deepcopy(only)
    one["totals"]["LIVE"]["open_legs"], one["totals"]["PAPER"]["open_legs"] = 1, 0
    pg = open_page(b, 1440, 900, fleet=one, answer=other)
    pg.wait_for_selector("[data-testid=payoff-card]")
    pg.evaluate("document.querySelector('[data-testid=payoff-card]').scrollIntoView()")
    pg.wait_for_timeout(500)
    t = pg.inner_text("[data-testid=payoff-card]")
    check("TC-PAYOFF-0037", "No NIFTY option is open here." in t and "BANKNIFTY26NOV57000CE" in t and "together" not in t, "only another instrument open: said so, it is named, and no 'open legs together'")
    pg.context.close()

    print("Standard user")
    pg = open_page(b, 1440, 900, admin=False)
    card(pg)
    pg.click("[data-testid=payoff-legs]")
    t = pg.inner_text("[data-testid=payoff-card]")
    check("TC-PAYOFF-0036", "Icarus, Timberwolf" in t and not any(x in t for x in ("IC_V2", "TMA_V2", "Iron Condor", "TMA V2")), "codenames only, the same chart")
    shot(pg, "1440-dark-standard")
    pg.context.close()
    b.close()

print(f"\n{N[0] - len(fails)}/{N[0]} checks passed" + (f"; failed: {', '.join(fails)}" if fails else ""))
sys.exit(1 if fails else 0)
