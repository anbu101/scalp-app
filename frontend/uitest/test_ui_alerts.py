"""
test_ui_alerts.py — UI_SAY_IT_20261225 (TD-356): the bell and the pop-ups, in a real browser on the BUILT frontend, fed by
the REAL in-app feed (app/event_bus) through its real route. After a reload the bell holds today's alerts again; nothing pops
up or sounds a second time; what was read stays read. An error pop-up stays until it is closed; three stand at most.
What an alert says, and its one button, follow the licence (app/event_bus/alert_words.py; every text: test_alert_words.py).
── UI_FIT_20261225 ── (TD-357) On a phone one pop-up stands at a time, above today's P&L and the tab bar; in the car above its bar.
It may run while Scalp is open: a port of its own, and the browser reaches no other host.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_alerts.py [--shots FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import re
import socket
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
from calm_fixture import INDICES, MARKET, METERS                       # noqa: E402
from dash_fixture import FLEET                                         # noqa: E402
from app.event_bus import inapp_events as EV                           # noqa: E402
from app.license import license_state as LIC                           # noqa: E402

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
SET.write_text(json.dumps({"dashboard_layout": "modern", "theme": "dark"}))
IST = timezone(timedelta(hours=5, minutes=30))
NOW = "2026-11-17T13:05:00+05:30"                                      # what the page's clock says
SYM = "NIFTY26N1724500PE"
IC = {"id": "IC_V2", "can_close": True, "known": True, "pnl": -12350.0, "legs": [{"symbol": SYM, "side": "SELL", "qty": 195}]}
RAW = re.compile(r"[A-Z]{2,5}_[A-Z0-9_]+|REJECTED|DEAD|\d{12,}|10\.0\.0\.1|headroom|SL moved|session LOST|\"(?:code|strategy_id|raw)\"|\b(?i:stop|target|wing|hedge)\b")
fails, N = [], [0]


def check(tc, cond, msg, detail=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + ("" if cond else f"   -> {str(detail)[:400]}"))
    if not cond:
        fails.append(tc)


# ── the app's side: its clock, its alerts, its licence, a restart ──
CLOCK = [0.0]
EV.time = type("T", (), {"time": staticmethod(lambda: CLOCK[0])})


def at(hhmm, day=17):
    CLOCK[0] = datetime(2026, 11, day, int(hhmm[:2]), int(hhmm[3:]), tzinfo=IST).timestamp()


def app_start(hhmm, day=17, run="run-1"):
    at(hhmm, day)
    with EV._lock:
        EV._events.clear()
        EV._next_id = 1
        EV.STARTED_AT, EV.START_ID = CLOCK[0], run


def alert(hhmm, code, text, severity="error", sid="VET_V1", mode="live", symbol=""):
    at(hhmm)
    EV.record_alert(code, text, severity=severity, strategy_id=sid, mode=mode, symbol=symbol)


def licence(admin):
    LIC.LICENSE_STATUS = LIC.LicenseStatus.VALID
    LIC.ENTITLEMENTS = {"ui_level": "admin" if admin else "standard", "strategies": ["*"] if admin else ["IC_V2", "TMA_V2", "TSG_V1", "VET_V1"]}
    U.LICENSE.update(ui_level="admin" if admin else "user", strategies=LIC.ENTITLEMENTS["strategies"])


# ── the page's side ──
ZERODHA = {"connected": True, "configured": True, "trading_enabled": True}
SOUND = """window.__tones = 0; for (const k of ['AudioContext', 'webkitAudioContext']) { const A = window[k]; if (A) window[k] = class extends A { constructor() { super(); window.__tones += 1; } }; }"""


def reply(body):
    return lambda route: route.fulfill(json=body)


def context(b, w=1440, h=900, touch=False):
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", has_touch=touch, is_mobile=touch)
    ctx.add_init_script(SOUND)
    return ctx


def open_page(ctx, path="/", js="", listen=None):
    pg = ctx.new_page()
    pg.errors = []
    if listen:
        pg.on("response", listen)
    pg.on("pageerror", lambda e: pg.errors.append(str(e)[:200]))
    pg.clock.set_fixed_time(NOW)
    if js:
        pg.add_init_script(js)
    for url, body in (("**/api/fleet/today", FLEET), ("**/api/fleet/indices", INDICES), ("**/market_indices", MARKET), ("**/positions/today*", {"open": [], "closed": []}),
                      ("**/paper_trades", {"open": [], "closed": []}), ("**/api/replay/meters*", {"ok": True, "meters": METERS, "errors": {}})):
        pg.route(url, reply(body))
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True)))
    pg.route("**/zerodha/status", lambda r: r.fulfill(json=ZERODHA))
    pg.route("**/status", lambda r: r.fulfill(json={"backend": "UP", "engine": "RUNNING", "market": "OPEN", "mode": "LIVE", "trading_day": True})
             if r.request.url.endswith(f":{PORT}/status") or r.request.url.endswith(":47321/status") else r.fallback())
    pg.route("**/api/replay/find*", lambda r: r.fulfill(status=404, json={"detail": "no trade"}))
    pg.goto(f"http://preview.test:{PORT}/#{path}", wait_until="domcontentloaded")
    ready(pg)
    return pg


def ready(pg):
    pg.wait_for_selector("button[title=Notifications]", timeout=30000)
    pg.wait_for_selector(".boot-overlay", state="detached", timeout=30000)
    pg.wait_for_timeout(600)


def reload(pg):
    pg.reload(wait_until="domcontentloaded")
    ready(pg)


BADGE = """() => { const s = [...document.querySelectorAll('button[title=Notifications] span')].find(e => /^\\d+\\+?$/.test(e.innerText.trim()));
  if (!s) return [0, '']; const [r, g, b] = getComputedStyle(s).backgroundColor.match(/\\d+/g).map(Number); return [Number(s.innerText), r > 200 && g < 110 && b < 110 ? 'red' : 'amber']; }"""
ROWS = """() => [...document.querySelectorAll('[data-testid=bell-list] [data-alert]')].map(e => ({ sev: e.dataset.severity, title: e.querySelector('[data-part=title]').innerText.trim(), time: e.querySelector('[data-part=time]').innerText.trim(),
  text: (e.querySelector('[data-part=text]') || { innerText: '' }).innerText.trim(), raw: (e.querySelector('[data-testid=bell-raw]') || { innerText: '' }).innerText.trim(), button: (e.querySelector('button') || { innerText: '' }).innerText.trim(), isNew: e.innerText.includes('● new'), mode: (e.querySelector('[data-mode]') || { innerText: '' }).innerText.trim() }))"""
POPS = "() => [...document.querySelectorAll('[data-testid=pop-up]')].map(e => e.innerText.replace(/\\s+/g, ' ').trim())"
MORE = "() => { const e = document.querySelector('[data-testid=pop-ups-more]'); return e ? [...e.querySelectorAll('button')].map(b => b.innerText.trim()) : []; }"
PLACE = """() => { const at = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }; const box = document.querySelector('[data-testid=pop-ups]');
  const low = document.querySelector('[data-testid=phone-whose]')?.parentElement || document.querySelector('[data-testid=car-bar]'); const text = document.querySelector('[data-testid=pop-up]').querySelector('div > div:nth-child(2)');
  return { box: at(box), bar: at(low)[1], over: document.documentElement.scrollWidth - document.documentElement.clientWidth, press: [...box.querySelectorAll('button')].flatMap(e => { const r = e.getBoundingClientRect(); return [r.width, r.height]; }),
    lines: Math.round(text.lastElementChild.getBoundingClientRect().height / parseFloat(getComputedStyle(text.lastElementChild).lineHeight)) }; }"""
# the buttons of an open question, and of a bar of the page, that a finger cannot reach: something else lies over them
REACH = """(where) => { const q = [...document.querySelectorAll(where)].pop(), all = [...q.querySelectorAll('button')]; const free = (e) => { e.scrollIntoView({ block: 'nearest' }); const r = e.getBoundingClientRect();
  return [[r.left + r.width / 2, r.top + r.height / 2], [r.left + 3, r.top + 3], [r.right - 3, r.bottom - 3]].every(([x, y]) => q.contains(document.elementFromPoint(x, y))); };
  return [all.length, all.filter(e => !free(e)).map(e => e.innerText)]; }"""
# as settings/UnsavedBar.jsx draws it: 108 px (── UI_CHECK2_20261228 ── the phone's line at the bottom is two lines high) above the lower edge on a phone, 40 on a computer
BAR = """() => { const e = document.createElement('div'); e.dataset.testid = 'unsaved-bar'; e.style.cssText = `position:fixed;left:12px;right:12px;bottom:${innerWidth < 768 ? 108 : 40}px;height:118px;z-index:50;display:flex;align-items:flex-end`;
  e.innerHTML = '<button style="flex:1;height:44px">Undo</button><button style="flex:1;height:44px">Save</button>'; document.body.append(e); }"""
badge = lambda pg: tuple(pg.evaluate(BADGE))
rows = lambda pg: pg.evaluate(ROWS)
pops = lambda pg: pg.evaluate(POPS)
more = lambda pg: pg.evaluate(MORE)


def bell(pg):
    pg.click("button[title=Notifications]")
    pg.wait_for_timeout(150)


def until(pg, fn, ms=9000):
    for _ in range(ms // 150):
        if fn():
            return True
        pg.wait_for_timeout(150)
    return False


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, name + ".png"))


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])

    print("The window is opened at 13:05, the alerts are from before")
    licence(True)
    app_start("08:50")
    alert("09:41", "DEAD_ENTRY", "VET_V1: entry order REJECTED, no position opened")
    alert("12:24", "RELAY_UP", "Order relay back online.", severity="info", sid="")
    alert("12:59", "ENTRY_TIMEOUT", "VET_V1: NIFTY26N1724500PE not filled within 50s, cancelled", severity="warning", mode="paper")
    ctx = context(b)
    pg = open_page(ctx)
    pg.wait_for_timeout(3500)
    check("TC-UIAL-0101", badge(pg) == (3, "red"), "the badge counts the alerts from before, red because one is an error", badge(pg))
    check("TC-UIAL-0102", pops(pg) == [] and pg.evaluate("window.__tones") == 0, "none of them pops up or makes a sound", (pops(pg), pg.evaluate("window.__tones")))
    bell(pg)
    r = rows(pg)
    shot(pg, "bell-1440")
    check("TC-UIAL-0103", [x["time"] for x in r] == ["12:59", "12:24", "09:41"], "the bell lists them, newest first, with the time", r)
    check("TC-UIAL-0104", "Alerts today" in pg.inner_text("[data-testid=bell-panel]") and pg.inner_text("[data-testid=bell-note]") ==
          "The app was started at 08:50. Earlier alerts are in Telegram and the log.", "it is called Alerts today and ends with since when it knows", pg.inner_text("[data-testid=bell-panel]"))
    check("TC-UIAL-0105", all(x["isNew"] for x in r) and badge(pg)[0] == 0, "the unread ones stay marked while the list is open; the badge is gone", (r, badge(pg)))
    bell(pg)
    reload(pg)
    check("TC-UIAL-0106", badge(pg)[0] == 0, "after a reload what was read stays read", badge(pg))
    bell(pg)
    r = rows(pg)
    check("TC-UIAL-0106", len(r) == 3 and not any(x["isNew"] for x in r), "… and each alert is in the list once", r)
    bell(pg)

    print("An alert arrives while the window is open")
    alert("13:04", "GTT_FAIL", "VET_V1: stop could not be placed at the broker")
    check("TC-UIAL-0107", until(pg, lambda: len(pops(pg)) == 1) and badge(pg) == (1, "red"), "it pops up once, and the badge counts it", (pops(pg), badge(pg)))
    alert("13:05", "ENTRY_TIMEOUT", "TMA_V2: not filled, cancelled", severity="warning", sid="TMA_V2")
    until(pg, lambda: len(pops(pg)) == 2)
    pg.wait_for_timeout(9500)
    left = pops(pg)
    check("TC-UIAL-0108", len(left) == 1 and "Velvet VET V1: stop not at Zerodha" in left[0], "after ten seconds the warning has gone by itself, the error still stands", left)
    reload(pg)
    pg.wait_for_timeout(3500)
    check("TC-UIAL-0109", pops(pg) == [] and badge(pg) == (2, "red"), "a reload brings neither of them back as a pop-up; both stay unread in the bell", (pops(pg), badge(pg)))

    print("Five in a row")
    for i in range(5):
        alert("13:05", "GTT_FAIL", f"VET_V1: stop number {i + 1} could not be placed", sid="VET_V1", symbol=f"NIFTY26N17245{i}0PE")
        CLOCK[0] += 1
    until(pg, lambda: badge(pg)[0] == 7)
    pg.wait_for_timeout(400)
    shot(pg, "five-1440")
    check("TC-UIAL-0110", len(pops(pg)) == 3 and more(pg) == ["2 more in the bell", "Close all"], "three pop-ups and one line for the rest", (len(pops(pg)), more(pg)))
    pg.evaluate("window.dispatchEvent(new CustomEvent('scalp:refused', { detail: 'This device may only look.' }))")
    pg.wait_for_timeout(300)
    check("TC-UIAL-0111", any("This device may only look." in x for x in pops(pg)) and more(pg)[0] == "3 more in the bell",
          "the answer to a press is never the one that folds away", (pops(pg), more(pg)))
    pg.click("[data-testid=pop-ups-more] button >> nth=0")
    pg.wait_for_timeout(300)
    check("TC-UIAL-0112", len(rows(pg)) == 10 and len(pops(pg)) == 1 and badge(pg)[0] == 0, "\"more in the bell\" opens the bell; the alerts' pop-ups go, they are all in the list", (len(rows(pg)), pops(pg), badge(pg)))
    pg.click("[data-testid=pop-up] button")
    bell(pg)
    for i in range(4):
        alert("13:05", "GTT_FAIL", f"VET_V1: stop {i} is missing", symbol=f"NIFTY26N17246{i}0PE")
    until(pg, lambda: len(more(pg)) == 2)
    pg.click("[data-testid=pop-ups-more] button >> nth=1")
    pg.wait_for_timeout(200)
    check("TC-UIAL-0113", pops(pg) == [] and more(pg) == [] and badge(pg)[0] == 4, "Close all closes the pop-ups; the bell keeps the alerts, unread", (pops(pg), badge(pg)))

    print("The app is started again while the window stays open; a cleared list; an empty day")
    app_start("13:05", run="run-2")
    alert("13:05", "IC_GTT_FAIL", "IC_V2: stop could not be placed", sid="IC_V2")
    check("TC-UIAL-0114", until(pg, lambda: len(pops(pg)) == 1), "its first alert after the restart pops up, though its number is a low one again", pops(pg))
    bell(pg)
    check("TC-UIAL-0115", len(rows(pg)) == 15 and pg.locator("[data-testid=bell-note]").count() == 0, "the alerts from before the restart are still in the open window, so no line says they are not", len(rows(pg)))
    pg.click("text=Clear all")
    pg.wait_for_timeout(200)
    check("TC-UIAL-0116", rows(pg) == [] and "You have cleared the list." in pg.inner_text("[data-testid=bell-list]"), "Clear all empties the list and says so", pg.inner_text("[data-testid=bell-list]"))
    reload(pg)
    bell(pg)
    check("TC-UIAL-0116", rows(pg) == [] and badge(pg)[0] == 0, "… also after a reload", rows(pg))
    bell(pg)
    alert("13:05", "GTT_FAIL", "VET_V1: a later one")
    until(pg, lambda: badge(pg)[0] == 1)
    check("TC-UIAL-0116", badge(pg)[0] == 1, "… and a later alert is there", badge(pg))
    app_start("08:50", day=16, run="run-3")
    at("13:05")
    reload(pg)
    bell(pg)
    t = pg.inner_text("[data-testid=bell-list]")
    check("TC-UIAL-0117", "Nothing needed your attention today." in t and "started" not in t, "an app that runs since yesterday and had nothing: it says so", t)
    app_start("12:04", run="run-4")
    at("13:05")
    reload(pg)
    bell(pg)
    t = pg.inner_text("[data-testid=bell-list]")
    check("TC-UIAL-0117", "No alerts so far." in t and "started at 12:04" in t and "Nothing needed" not in t, "started at 12:04: it does not speak for the time before", t)
    check("TC-UIAL-0118", pg.errors == [], "no errors on the page", pg.errors[:3])
    ctx.close()

    print("What an alert says, and its button")
    app_start("08:50", run="run-5")
    alert("09:41", "BUY_DEAD", f"{SYM} order REJECTED 251117000123456", sid="VET_V1", symbol=SYM)
    alert("10:05", "RELAY_DOWN", "All order relays are DOWN: http://10.0.0.1:8080 refused", sid="")
    alert("10:20", "IC_MARGIN_BLOCK", "IC_V2 entry blocked: margin shortfall (required ₹1,12,000 + 10% headroom = ₹1,23,200, available ₹98,500)", severity="warning", sid="IC_V2")
    alert("11:10", "IC_MTC", f"{SYM} SL moved to cost 40", severity="info", sid="IC_V2")
    at("13:05")
    ctx = context(b)
    pg = open_page(ctx, "/connections")
    until(pg, lambda: badge(pg)[0] == 4)
    bell(pg)
    r = rows(pg)
    shot(pg, "words-admin-1440")
    check("TC-UIAL-0119", [(x["title"], x["text"], x["button"]) for x in r[1:]] == [
              ("Icarus IC V2: not enough margin", "₹1,23,200 needed, ₹98,500 available. No order was sent.", "Open Icarus IC V2"),
              ("Orders cannot reach Zerodha", "The static IP server did not answer twice in a row. The app keeps checking and tries to repair it if it stays silent. Check your open positions in Kite.", "Open Connections"),
              ("Velvet VET V1: order rejected", "Zerodha did not take the order. No position was opened.", "Open Velvet VET V1")]
          and r[3]["raw"] == f"{SYM} order REJECTED 251117000123456", "an admin reads a plain sentence with the strategy's name, one button where something can be done, and the app's own text small below", r)
    pg.click("text=Open Velvet VET V1")
    ok = until(pg, lambda: pg.evaluate("location.hash") == "#/" and pg.locator("[data-strategy=VET_V1][aria-current=true]").count() == 1)
    check("TC-UIAL-0120", ok and pg.locator("[data-testid=bell-panel]").count() == 0, "\"Open Velvet VET V1\" on another page goes to the Dashboard with Velvet VET V1 chosen, and the list closes", pg.evaluate("location.hash"))
    bell(pg)
    pg.click("text=Open Icarus IC V2")
    ok = until(pg, lambda: pg.locator("[data-strategy=IC_V2][aria-current=true]").count() == 1)
    check("TC-UIAL-0121", ok and pg.locator("[aria-current=true][data-strategy=VET_V1]").count() == 0, "on the Dashboard itself the button chooses the other strategy")

    print("Signed out of Zerodha")
    pg.evaluate("window.open = (u) => { window.__opened = u; return {}; }")
    pg.route("**/zerodha/login-url", lambda q: q.fulfill(json={"login_url": "https://kite.zerodha.test/login"}))
    ZERODHA["connected"] = False
    ok = until(pg, lambda: any("Zerodha signed out" in x for x in pops(pg)), 12000)
    alert("13:05", "CRITICAL", "Kite session LOST at 13:05 — strategies have no prices and cannot place orders. Log in to Kite again now. LIVE strategies affected: IC_V2.", sid="")
    pg.wait_for_timeout(4000)
    bell(pg)
    r = [x for x in rows(pg) if "signed out" in x["title"]]
    check("TC-UIAL-0122", ok and len(r) == 1 and (r[0]["text"], r[0]["button"], r[0]["mode"]) == ("Live orders cannot be placed or closed until you log in.", "Log in to Zerodha", "")
          and "Kite session LOST" in r[0]["raw"], "the page sees the logout, the app reports it a little later: one line, with the login", r)
    pg.click("[data-testid=bell-list] >> text=Log in to Zerodha")
    check("TC-UIAL-0123", until(pg, lambda: pg.evaluate("window.__opened") == "https://kite.zerodha.test/login"), "the button opens Zerodha's login page", pg.evaluate("window.__opened"))
    ZERODHA["connected"] = True
    ok = until(pg, lambda: badge(pg)[0] == 1, 12000)
    bell(pg)
    r = rows(pg)
    check("TC-UIAL-0123", ok and any(x["title"] == "Zerodha connected again" for x in r) and not any(x["button"].startswith("Log in") for x in r), "once logged in nothing asks for a login any more", r[:2])
    bell(pg)

    print("Twice about the same, and the licence changes while the window is open")
    pg.evaluate("document.querySelectorAll('[data-testid=pop-up] button').forEach(b => b.click())")
    alert("13:05", "BUY_DEAD", f"{SYM} order REJECTED", sid="BRK_V1", symbol=SYM)
    alert("13:05", "CRITICAL", f"Entry order REJECTED for {SYM} order_id=2. No position taken.", sid="")      # telegram_api.notify_critical puts it into the bell as well
    ok = until(pg, lambda: len(pops(pg)) == 1)
    pg.wait_for_timeout(3500)
    check("TC-UIAL-0124", ok and len(pops(pg)) == 1 and badge(pg)[0] == 1 and "BRK V1: order rejected" in pops(pg)[0], "the strategy's own alert and the critical message about the same thing: one pop-up, one line", (pops(pg), badge(pg)))
    pg.click("[data-testid=pop-up] button")
    licence(False)
    bell(pg)
    until(pg, lambda: all(x["raw"] == "" for x in rows(pg)))   # ── UI_CHECK2_20261228 ── an admin's title says "Breaker" too
    check("TC-UIAL-0125", len(rows(pg)) == 6 and all(x["raw"] == "" for x in rows(pg)) and pops(pg) == [], "another licence: the open list is written again in its words, and nothing pops up", rows(pg))
    check("TC-UIAL-0118", pg.errors == [], "no errors on the page", pg.errors[:3])
    ctx.close()

    print("A standard licence")
    SET.write_text(json.dumps({"dashboard_layout": "modern", "theme": "dark", "audio_rules": {"TSG_V1": {"PAPER": True, "LIVE": False}}}))
    ctx = context(b)
    sent = []
    pg = open_page(ctx, "/connections", listen=lambda a: sent.append(a.text()) if "/api/app/events" in a.url else None)
    until(pg, lambda: badge(pg)[0] == 5)
    bell(pg)
    r = rows(pg)
    shot(pg, "words-standard-1440")
    check("TC-UIAL-0126", [(x["title"], x["button"]) for x in r[2:]] == [("Icarus: not enough margin", "Open Icarus"), ("Orders cannot reach Zerodha", "Open Connections"), ("Velvet: order rejected", "Open Velvet")]
          and (r[0]["title"], r[0]["button"]) == ("Breaker: order rejected", "Open Breaker"), "the code names, plain words, the same buttons", r)
    page = pg.evaluate("document.querySelector('[data-testid=bell-panel]').outerHTML")
    check("TC-UIAL-0127", not RAW.search(page) and sent and not RAW.search(sent[0]) and not any(x["raw"] for x in r), "no id, code, order number, rule or raw text: not on the page, and not in what the page was sent either", (RAW.findall(page), RAW.findall(sent[0])))
    pg.click("text=Open Velvet")
    ok = until(pg, lambda: pg.evaluate("location.hash") == "#/" and pg.locator("[data-strategy=VET_V1][aria-current=true]").count() == 1)
    check("TC-UIAL-0128", ok, "\"Open Velvet\" goes to the Dashboard with Velvet chosen")
    quiet = pg.evaluate("window.__tones")
    at("13:05")
    EV.record_event("SL", strategy_id="TSG_V1", symbol=SYM, side="SELL", mode="live", entry_price=100.0, exit_price=130.0, pnl=-1950.0)
    ok = until(pg, lambda: len(pops(pg)) == 1)
    check("TC-UIAL-0129", ok and pops(pg)[0].startswith(f"⚠ Tigris · Closed {SYM} −₹1,950 · LIVE") and "Stop" not in pops(pg)[0], "a trade that closed: whose, what and how much, not by which rule", pops(pg))
    check("TC-UIAL-0130", pg.evaluate("window.__tones") == quiet, "… and without a sound, as that strategy's live sounds are off in Settings", pg.evaluate("window.__tones"))
    EV.record_event("TP", strategy_id="VET_V1", symbol=SYM, side="BUY", mode="paper", entry_price=100.0, exit_price=130.0, pnl=1950.0)
    ok = until(pg, lambda: any("Velvet · Closed" in x for x in pops(pg)))
    check("TC-UIAL-0130", ok and pg.evaluate("window.__tones") == quiet + 1, "another strategy is heard", (pops(pg), pg.evaluate("window.__tones")))
    check("TC-UIAL-0127", not any(RAW.search(x) for x in sent), "nothing of it in any answer of the feed", [RAW.findall(x) for x in sent if RAW.search(x)][:3])
    check("TC-UIAL-0118", pg.errors == [], "no errors on the page", pg.errors[:3])
    ctx.close()

    # ── UI_FIT_20261225 ── (TD-357)
    print("On a phone and in the car: one at a time")
    licence(True)
    SET.write_text(json.dumps({"dashboard_layout": "modern", "theme": "dark"}))
    LONG = ("Account loss limit: LIVE trades are down ₹62,300 today. No new LIVE trades today (your limit is ₹60,000). Open trades keep their stops and exits. "
            "You can allow new trades again on the Dashboard.")
    for w, h in ((390, 844), (320, 568), (280, 240)):
        car, at_ = h == 240, f"{w}x{h}"
        app_start("08:50", run=f"run-{w}")
        at("13:05")
        ctx = context(b, w, h, touch=True)
        for url, body in (("**/api/guard/status", {"ok": True, "stopped": False, "job": None}), ("**/api/guard/open", {"ok": True, "running": False, "rows": [IC]}),
                          ("**/api/relay/status", {"configured": True, "active": True, "relays": [], "relay_ip": "10.0.0.1"})):
            ctx.route(url, reply(body))
        pg = open_page(ctx)
        for i in range(3):
            alert("13:05", "GTT_FAIL", "VET_V1: stop could not be placed", symbol=f"NIFTY26N17245{i}0PE")
        until(pg, lambda: len(more(pg)) == 2)
        pg.wait_for_timeout(500)
        shot(pg, f"three-{at_}")
        check("TC-UIAL-0140", len(pops(pg)) == 1 and "24520" in pops(pg)[0] and more(pg) == ["2 more in the bell", "Close all"], f"{at_}: the newest stands, one line says how many more there are", (pops(pg), more(pg)))
        m = pg.evaluate(PLACE)
        check("TC-UIAL-0141", m["box"][3] <= m["bar"] and m["box"][1] > 0 and m["box"][0] >= 0 and m["box"][2] <= w and m["over"] <= 0, f"{at_}: it stands inside the screen, above the P&L line and the tabs", m)
        if not car:
            check("TC-UIAL-0141", m["box"][3] - m["box"][1] <= h * (0.36 if w < 340 else 1 / 3) and min(m["press"]) >= 44, f"{at_}: at most a third of the screen is covered (a little more at 320 px, where the name takes a line of its own), and its buttons are big enough for a finger", m)
        pg.click("[data-testid=pop-up] button")
        pg.wait_for_timeout(200)
        check("TC-UIAL-0142", len(pops(pg)) == 1 and "24510" in pops(pg)[0] and more(pg)[0] == "1 more in the bell", f"{at_}: closed, the one before it comes", (pops(pg), more(pg)))
        pg.evaluate("window.scrollTo(0, 400)")
        pg.click("[data-testid=pop-ups-more] button >> nth=0")
        pg.wait_for_timeout(300)
        panel = pg.evaluate("(() => { const r = document.querySelector('[data-testid=bell-panel]').getBoundingClientRect(); return [r.left, r.top, r.right]; })()")
        check("TC-UIAL-0143", len(rows(pg)) == 3 and pops(pg) == [] and pg.evaluate("scrollY") == 0 and panel[0] >= 0 and panel[1] >= 0 and panel[2] <= w, f"{at_}: \"1 more in the bell\" opens the list at the top of the page, from wherever it was scrolled to", (len(rows(pg)), panel))
        shot(pg, f"bell-{at_}")
        bell(pg)
        alert("13:05", "CRITICAL", LONG, sid="")
        until(pg, lambda: len(pops(pg)) == 1)
        pg.wait_for_timeout(500)
        shot(pg, f"long-{at_}")
        m = pg.evaluate(PLACE)
        check("TC-UIAL-0144", m["lines"] <= 4 and m["box"][1] > 0 and m["box"][3] <= m["bar"], f"{at_}: a long alert takes four lines at most", m)
        bell(pg)
        check("TC-UIAL-0144", "You can allow new trades again on the Dashboard." in rows(pg)[0]["text"], f"{at_}: … and is whole in the bell", rows(pg)[0])
        bell(pg)
        free = []
        if not car:                                                        # the car has no Stop button
            pg.click("[data-testid=stop-trading]")
            alert("13:05", "GTT_FAIL", "VET_V1: stop could not be placed", symbol="NIFTY26N1724600PE")
            until(pg, lambda: len(pops(pg)) == 1)
            free.append(pg.evaluate(REACH, "[aria-modal=true]"))
            pg.click("[data-testid=stop-dialog] >> text=Close everything…")
            pg.wait_for_selector("text=before charges")
            free.append(pg.evaluate(REACH, "[aria-modal=true]"))
            shot(pg, f"stop-{at_}")
            check("TC-UIAL-0145", free == [[4, []], [2, []]] and len(pops(pg)) == 1, f"{at_}: an alert arrives while the Stop window is open: every button of the window can still be pressed", free)
            for word in ("Back", "Cancel"):
                pg.locator("[data-testid=stop-dialog]").get_by_role("button", name=word, exact=True).click()
        pg.evaluate("location.hash = '#/connections'")
        pg.get_by_role("button", name="Turn it off", exact=True).click()
        alert("13:05", "GTT_FAIL", "VET_V1: stop could not be placed", symbol="NIFTY26N1724610PE")
        until(pg, lambda: any("24610" in x for x in pops(pg)))
        q = pg.evaluate(REACH, "[aria-modal=true]")
        shot(pg, f"ask-{at_}")
        check("TC-UIAL-0145", q == [2, []] and len(pops(pg)) == 1, f"{at_}: the same while a page asks a question (the order relay)", q)
        pg.click("[data-testid=ask-cancel]")
        if not car:
            pg.evaluate(BAR)
            ok = until(pg, lambda: pg.evaluate(REACH, "[data-testid=unsaved-bar]") == [2, []], 2000)
            m = pg.evaluate(PLACE)
            shot(pg, f"bar-{at_}")
            check("TC-UIAL-0146", ok and m["box"][1] > 0, f"{at_}: the bar \"Not saved yet\" of Settings stands there: the pop-up stands above it", (pg.evaluate(REACH, "[data-testid=unsaved-bar]"), m))
            pg.evaluate("document.querySelector('[data-testid=unsaved-bar]').remove()")
            check("TC-UIAL-0146", until(pg, lambda: pg.evaluate(PLACE)["bar"] - pg.evaluate(PLACE)["box"][3] < 20, 2000), f"{at_}: … and goes down again when the bar has gone", pg.evaluate(PLACE))
        check("TC-UIAL-0118", pg.errors == [], "no errors on the page", pg.errors[:3])
        ctx.close()

    app_start("08:50", run="run-wide")
    at("13:05")
    ctx = context(b)
    pg = open_page(ctx)
    for i in range(5):
        alert("13:05", "GTT_FAIL", "VET_V1: stop could not be placed", symbol=f"NIFTY26N17245{i}0PE")
    until(pg, lambda: len(more(pg)) == 2)
    pg.evaluate(BAR)
    ok = until(pg, lambda: pg.evaluate(REACH, "[data-testid=unsaved-bar]") == [2, []], 2000)
    shot(pg, "bar-1440")
    check("TC-UIAL-0146", ok and len(pops(pg)) == 3, "on a computer the three pop-ups stand above that bar too", pg.evaluate(REACH, "[data-testid=unsaved-bar]"))
    ctx.close()

    if SHOTS:                                                              # to look at: light and kolam, a computer and a phone, both licences
        for theme in ("light", "kolam"):
            SET.write_text(json.dumps({"dashboard_layout": "modern", "theme": theme}))
            for admin in (True, False):
                licence(admin)
                for w, h in ((1440, 900), (390, 844)):
                    app_start("08:50", run=f"pic-{theme}-{admin}-{w}")
                    alert("09:41", "BUY_DEAD", f"{SYM} order REJECTED", sid="VET_V1", symbol=SYM)
                    alert("10:20", "IC_MARGIN_BLOCK", "IC_V2 entry blocked: margin shortfall (required ₹1,12,000 + 10% headroom = ₹1,23,200, available ₹98,500)", severity="warning", sid="IC_V2")
                    at("13:05")
                    ctx = context(b, w, h, touch=w == 390)
                    pg = open_page(ctx)
                    who = "admin" if admin else "user"
                    bell(pg)
                    pg.wait_for_timeout(300)
                    shot(pg, f"bell-{theme}-{who}-{w}")
                    bell(pg)
                    for i in range(5):
                        alert("13:05", "GTT_FAIL", "VET_V1: stop could not be placed", symbol=f"NIFTY26N17245{i}0PE")
                    until(pg, lambda: len(more(pg)) == 2)
                    pg.wait_for_timeout(500)
                    shot(pg, f"five-{theme}-{who}-{w}")
                    ctx.close()
    b.close()

print(f"\n{N[0] - len(fails)}/{N[0]} checks passed")
sys.exit(1 if fails else 0)
