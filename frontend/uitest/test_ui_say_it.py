"""
test_ui_say_it.py — UI_SAY_IT_20261225 (TD-356, package 1 of the UI review): the app says it when something is off.
Trading paused, a broker signed out, today's trades not readable, a save that did not work, and Setup's last step.
Real browser, BUILT frontend, the REAL /api/global_config on a throw-away HOME; the brokers are answered here. Like
test_ui_car.py it serves the page on a port of its own, so it may run while Scalp is open.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_say_it.py [--shots FOLDER] [--only dash,signed_out,hours,unread,connections,setup]   [CHROME=/path/to/chrome]
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ui_page import Page, check, switch, WIDE, PHONE, ROWS, NO_ROWS, FLEET, MARKET, run   # noqa: E402

PAUSED = ("trading", "warn", "Trading is paused. No new live trades. Open trades keep their stops and still exit. Turn trading on")
Z_OUT = ("zerodha", "bad", "Zerodha is signed out. Live orders cannot be placed or closed until you log in. Log in to Zerodha")
A_OUT = ("angel", "bad", "Angel One is signed out. Live orders there cannot be placed or closed until it is logged in again. Log in to Angel One")


def dash(b):
    print("The Dashboard's lines")
    for layout in ("modern", "classic", "legacy"):
        p = Page(b, layout=layout)
        got = (p.lines(), p.head(), "TRADING ON" in p.text("[data-testid=status-bar]").upper())
        check("TC-SAY-0001", got == ([], ("", "good"), True) and p.close() is True, f"{layout}: all is well: no line, the header is green, the bottom bar says Trading on", got)

    for size, tag, layout, theme in ((WIDE, "1440", "modern", "dark"), (PHONE, "390", "modern", "kolam"), (WIDE, "1440", "classic", "light"), (WIDE, "1440", "legacy", "arcade")):
        at = f"{layout} {tag}"
        p = Page(b, size, layout=layout, theme=theme, level="user", trading=False)
        p.shot(f"paused-{layout}-{tag}")
        got = p.lines()
        check("TC-SAY-0002", got == [PAUSED], f"{at}: trading paused: one amber line in plain words with the button that ends it", got)
        if size is WIDE:
            bar = p.text("[data-testid=status-bar]")
            check("TC-SAY-0003", p.head() == ("TRADING PAUSED", "warn") and "TRADING PAUSED" in bar.upper(), f"{at}: the header and the bottom bar say the same", (p.head(), bar[:200]))
        p.press("Turn trading on")
        got = p.lines()
        check("TC-SAY-0004", switch() is True and got == [] and (size is PHONE or p.head() == ("", "good")), f"{at}: Turn trading on is saved, the line goes and the header follows at once", (switch(), got))
        end = p.close()
        check("TC-SAY-0005", end is True, f"{at}: no error, no browser pop-up, not wider than the window", end)

    p = Page(b, trading=False)
    p.pg.route("**/api/global_config", lambda r: r.fulfill(status=500, json={"detail": "The settings file could not be written."}) if r.request.method == "POST" else r.fallback())
    p.press("Turn trading on")
    got = p.lines()
    p.shot("paused-not-saved")
    check("TC-SAY-0006", switch() is False and len(got) == 1 and "Trading was not turned on. The settings file could not be written." in got[0][2] and p.head()[0] == "TRADING PAUSED",
          "it could not be saved: the line stays, says so and why, and the header still says paused", got)
    p.close()


def signed_out(b):
    print("A broker is signed out")
    for size, tag in ((WIDE, "1440"), (PHONE, "390")):
        p = Page(b, size, zerodha=False, angel=False, positions=NO_ROWS, level="user", trading=False)
        p.shot(f"signed-out-{tag}")
        got = p.lines()
        check("TC-SAY-0007", got == [Z_OUT, A_OUT, PAUSED], f"{tag}: 13:05, both brokers signed out and trading paused: one line each, the brokers first", got)
        where = ["[data-testid=nav-pnl]"] if size is WIDE else ["[data-testid=phone-pnl]"]
        money = [p.text(w) for w in where]
        check("TC-SAY-0008", all(m and "—" in m and "₹" not in m for m in money), f"{tag}: today's P&L is a dash, not ₹0, while the broker cannot be read", money)
        if size is WIDE:
            check("TC-SAY-0009", p.head() == ("ZERODHA SIGNED OUT", "bad"), "the header says the worst of it, in red", p.head())
        p.press("Log in to Zerodha")
        opened = p.pg.evaluate("window.OPENED")
        check("TC-SAY-0010", opened == ["https://kite.zerodha.test/login"], f"{tag}: the button opens Zerodha's login page", opened)
        p.zerodha, p.positions = True, ROWS
        p.tick()
        check("TC-SAY-0011", [x[0] for x in p.lines()] == ["angel", "trading"], f"{tag}: logged in: that line goes with the next reading", p.lines())
        n = len([u for u, _ in p.posts if u.startswith("/api/acc2/force-login")])
        p.angel_answer = {"connected": False, "last_error": "Invalid totp"}
        p.press("Log in to Angel One")
        got = [x[2] for x in p.lines() if x[0] == "angel"]
        sent = len([u for u, _ in p.posts if u.startswith("/api/acc2/force-login")]) - n
        check("TC-SAY-0012", sent == 1 and got and "Angel One did not accept the login: Invalid totp" in got[0], f"{tag}: Angel One is asked once, and a refusal is said with its reason", (sent, got))
        end = p.close()
        check("TC-SAY-0005", end is True, f"signed out {tag}: no error, no browser pop-up, not wider than the window", end)

    p = Page(b, layout="legacy", zerodha=False, positions=NO_ROWS)
    t = p.body()
    check("TC-SAY-0041", t.count("Not known until Zerodha can be read") == 2 and "No open positions" not in t and "No closed positions" not in t.replace("No closed positions yet.", ""), "legacy: signed out, the two lists do not claim that nothing is open or closed", t[:900])
    p.close()

    p = Page(b, zerodha=False, login_url=(500, {"detail": "x"}))
    p.press("Log in to Zerodha")
    got = p.lines()
    check("TC-SAY-0013", len(got) == 1 and "The Zerodha login page could not be opened. Try again, or log in from Connections." in got[0][2], "the login page cannot be opened: the line says so", got)
    p.close()
    p = Page(b, PHONE, zerodha=False)
    p.pg.evaluate("window.BLOCK = true")
    p.press("Log in to Zerodha")
    got = p.lines()
    check("TC-SAY-0025", len(got) == 1 and "The browser did not open the login page. Allow pop-ups for this page and try again." in got[0][2], "a browser that blocks the login page: the line says what to do", got)
    p.close()


def hours(b):
    print("Outside market hours")
    p = Page(b, layout="classic", zerodha=False, clock="09:05")
    p.shot("classic-0905")
    want = [("zerodha", "warn", "Zerodha is signed out. Log in before the market opens at 09:15. Log in to Zerodha")]
    check("TC-SAY-0026", p.lines() == want and p.head() == ("ZERODHA SIGNED OUT", "warn"), "09:05, Classic (no 'Ready for the open'): an amber line that says until when", (p.lines(), p.head()))
    p.close()
    for layout, said in (("modern", "market holiday"), ("classic", "MARKET HOLIDAY"), ("legacy", "MARKET HOLIDAY")):
        p = Page(b, layout=layout, zerodha=False, trading_day=False)
        bar, t = p.text("[data-testid=status-bar]").upper(), p.body()
        p.shot(f"holiday-{layout}")
        check("TC-SAY-0027", p.lines() == [] and "MARKET HOLIDAY" in bar and "CLOSES IN" not in bar and said.upper() in t.split("Strategies")[0].upper().replace(bar, "") and p.head() == ("ZERODHA SIGNED OUT", "warn"),
              f"{layout}, an NSE holiday at 13:05: the page and the bottom bar say so, no countdown, no line about the login", (p.lines(), bar, p.head(), t[:300]))
        p.close()
    p = Page(b, zerodha=False, trading_day=False, clock="09:05")
    check("TC-SAY-0028", not p.text("[data-testid=ready-panel]") and p.lines() == [], "a holiday before 09:15: no 'Ready for the open'", (p.text("[data-testid=ready-panel]"), p.lines()))
    p.close()
    p = Page(b, trading=False, fleet=dict(FLEET, idle=[*FLEET.get("idle", []), {"id": "IC_V2", "mode": "PAPER"}]))
    got = p.lines()
    check("TC-SAY-0029", len(got) == 1 and "No new live trades. Open trades keep their stops and still exit. Some strategies pause their paper trades too." in got[0][2],
          "paused with a strategy on paper that reads the switch too: the line says so", got)
    p.close()
    p = Page(b, zerodha=False, angel=False, trading=False, clock="16:30")
    check("TC-SAY-0014", p.lines() == [PAUSED], "16:30: a signed-out broker is not news (every login ends at night), a paused switch still is", p.lines())
    p.close()
    p = Page(b, zerodha=False, trading=False, clock="09:05")
    row = p.text("[data-ready=trading]")
    p.shot("ready-0905")
    check("TC-SAY-0015", p.lines() == [] and row and "paused" in row.lower(), "09:05: no lines, 'Ready for the open' says that trading is paused", (p.lines(), row))
    p.pg.locator("[data-ready=trading]").get_by_role("button").click()
    p.pg.wait_for_timeout(600)
    row = p.text("[data-ready=trading]")
    check("TC-SAY-0016", switch() is True and row and "on" in row.lower() and "paused" not in row.lower(), "…and its button turns it on", (switch(), row))
    p.close()


def unread(b):
    print("Today's trades cannot be read")
    for size, tag in ((WIDE, "1440"), (PHONE, "390")):
        p = Page(b, size, fleet=(500, {"detail": "database is locked"}))
        t = p.body().split("Strategies")[0]
        p.shot(f"unread-{tag}")
        hero = p.text("[data-testid=calm-hero-none]")
        check("TC-SAY-0017", hero and "—" in hero and "Today's trades cannot be read right now. Scalp tries again every five seconds." in t and "₹0" not in t and "database is locked" not in p.body()
              and "No trades yet today" not in t, f"{tag}: a dash and one sentence, no ₹0, no technical text", (hero, t[:400]))
        p.fleet = FLEET
        p.tick()
        check("TC-SAY-0018", p.pg.locator("[data-testid=calm-hero-none]").count() == 0 and "cannot be read" not in p.body(), f"{tag}: the next good answer fills the page", p.body()[:300])
        p.fleet = (500, {"detail": "x"})
        p.tick()
        t = p.body()
        check("TC-SAY-0019", "not updated since 13:05" in t and p.pg.locator("[data-testid=calm-hero-none]").count() == 0, f"{tag}: after that a failed answer keeps the numbers and says from when they are", t[:400])
        end = p.close()
        check("TC-SAY-0005", end is True, f"unread {tag}: no error, no browser pop-up, not wider than the window", end)


def toast(p, words, wait=6000):
    try:
        p.pg.get_by_text(words).first.wait_for(timeout=wait)
        return True
    except Exception:
        return False


def connections(b):
    print("Connections")
    for size, tag in ((WIDE, "1440"), (PHONE, "390")):
        p = Page(b, size, path="/connections")
        now = lambda: p.text("[data-testid=trading-switch]")
        first = now()
        pause = lambda wait=600: (p.press("Stop trading", 300), p.press("Pause trading", wait))   # UI_ONE_LOOK_20261225: one dialog for every way to stop
        pause()
        paused = (now(), switch(), size == PHONE or "Trading paused" in p.body())   # a phone has no header: the row's own word is what it shows
        p.shot(f"conn-paused-{tag}")
        p.press("Turn on")
        check("TC-SAY-0020", first.startswith("On") and paused[0].startswith("Paused") and paused[1:] == (False, True) and now().startswith("On") and switch() is True,
              f"{tag}: Pause and Turn on are saved and shown at once, in the header's words", (first, paused, now(), switch()))
        refuse = lambda r: r.fulfill(status=500, json={"detail": "The settings file could not be written."}) if r.request.method == "POST" else r.fallback()
        p.pg.route("**/api/global_config", refuse)
        pause(300)
        check("TC-SAY-0021", toast(p, "Trading was not paused. The settings file could not be written.") and now().startswith("On"),
              f"{tag}: a switch that was not saved says so and why, and still stands on On", p.body()[-300:])
        end = p.close()
        check("TC-SAY-0005", end is True, f"connections {tag}: no error, no browser pop-up, not wider than the window", end)

    p = Page(b, path="/connections", zerodha=False)
    said = [p.text("body") and "Signed out" in p.text("[data-conn=Zerodha]") and "The login ends every night." in p.text("[data-conn=Zerodha]")]
    p.press("Log in to Zerodha")
    said.append(p.pg.evaluate("window.OPENED") == ["https://kite.zerodha.test/login"])
    p.close()
    p = Page(b, path="/connections", zerodha=False, login_url={})
    p.press("Log in to Zerodha")
    said.append(toast(p, "The Zerodha login page could not be opened."))
    check("TC-SAY-0022", all(said), "signed out: the page says so, the button opens the login page, and a login page that does not open is said", said)
    p.close()

    p = Page(b, path="/connections", angel=False)
    p.angel_answer = {"connected": False, "last_error": "Invalid totp"}
    colour = lambda words: p.pg.get_by_text(words).first.evaluate("(e) => getComputedStyle(e).color === getComputedStyle(document.querySelector('[data-testid=nav-state] span')).backgroundColor")
    said = ["Signed out" in p.body()]
    p.pg.get_by_role("button", name="Log in", exact=True).click()
    said += [toast(p, "Angel One did not accept the login: Invalid totp"), not colour("Angel One did not accept the login: Invalid totp")]
    p.angel_answer, p.angel = {"connected": True}, True
    p.pg.get_by_role("button", name="Log in", exact=True).click()
    p.tick()
    said += [toast(p, "Angel One is signed in."), colour("Angel One is signed in.")]
    p.shot("conn-angel")
    check("TC-SAY-0033", all(said), "Angel One: signed out in the same words as Zerodha, a refused login is said with its reason and is not green", said)
    p.close()

    p = Page(b, path="/connections", zerodha=None, positions=NO_ROWS)
    key, secret = p.pg.get_by_label("API key"), p.pg.get_by_label("API secret")
    p.press("Save the keys", 200)
    said = [toast(p, "Fill in both the API key and the API secret.")]
    answer = [500]
    p.pg.route("**/zerodha/configure", lambda r: r.fulfill(status=answer[0], json={"detail": "The keys file could not be written."} if answer[0] != 200 else {"status": "ok"}))
    key.fill("testkey")
    secret.fill("testsecret")
    p.press("Save the keys", 200)
    said += [toast(p, "The Zerodha keys were not saved"), secret.input_value() == "testsecret"]
    answer[0] = 200
    p.press("Save the keys", 200)
    said += [toast(p, "Zerodha keys saved")]
    p.shot("conn-keys-saved")
    check("TC-SAY-0023", all(said), "the Zerodha keys: what is missing, not saved (what was typed stays) and saved are each said in the app", said)
    end = p.close()
    check("TC-SAY-0005", end is True, "connections, new: no error, no browser pop-up, not wider than the window", end)

    p = Page(b, path="/connections", answers={"**/api/relay/status": lambda: {"configured": True, "active": True, "relays": [], "relay_ip": "10.0.0.1"}})
    off = [(500, {"detail": "x"})]
    p.pg.route("**/api/relay/disable", lambda r: r.fulfill(status=off[0][0], json=off[0][1]))
    sent = lambda: len([u for u, _ in p.posts if u.startswith("/api/relay/disable")])
    btn = p.pg.get_by_role("button", name="Turn it off", exact=True)
    btn.click()
    ask = p.pg.locator("[data-testid=ask]")
    ask.wait_for(timeout=5000)
    p.shot("conn-relay-ask")
    words = re.sub(r"\s+", " ", ask.inner_text())
    p.pg.locator("[data-testid=ask-cancel]").click()
    said = ["Turn the order relay off?" in words and "Zerodha refuses them" in words, sent() == 0 and ask.count() == 0]
    btn.click()
    p.pg.locator("[data-testid=ask-off]").click()
    said += [toast(p, "The order relay is still on"), sent() == 1]
    off[0] = (200, {"ok": True})
    btn.click()
    p.pg.locator("[data-testid=ask-off]").click()
    said += [toast(p, "The order relay is off"), sent() == 2]
    check("TC-SAY-0024", all(said), "the order relay: the app itself asks (the Mac app answered every browser question with no), Cancel sends nothing, the result is said", (said, words))
    p.close()


def setup(b):
    print("Setup")
    for size, tag, theme in ((WIDE, "1440", "dark"), (PHONE, "390", "light")):
        p = Page(b, size, path="/setup", level="user", trading=False, theme=theme)
        p.press("Finish setup")
        offer = p.text("[data-testid=setup-trading]")
        p.shot(f"setup-off-{tag}")
        check("TC-SAY-0030", offer and "Trading is still off" in offer and "One switch left" in p.body() and "You're all set" not in p.body(),
              f"{tag}: Setup's last page says that trading is still off and offers to turn it on", offer or p.body()[-400:])
        p.press("Turn trading on")
        t = p.body()
        p.shot(f"setup-on-{tag}")
        check("TC-SAY-0031", switch() is True and p.pg.locator("[data-testid=setup-trading]").count() == 0 and "You're all set ✓" in t and "Trading On" in t, f"{tag}: one press turns it on, and only then it is all set", (switch(), t[-400:]))
        end = p.close()
        check("TC-SAY-0005", end is True, f"setup {tag}: no error, no browser pop-up, not wider than the window", end)
    p = Page(b, path="/setup", level="user", trading=True)
    p.press("Finish setup")
    check("TC-SAY-0032", p.pg.locator("[data-testid=setup-trading]").count() == 0 and "You're all set ✓" in p.body(), "with trading on already: no offer", p.body()[-300:])
    p.close()


run(dash, signed_out, hours, unread, connections, setup)
