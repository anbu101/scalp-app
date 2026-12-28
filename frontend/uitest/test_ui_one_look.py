"""
test_ui_one_look.py — UI_ONE_LOOK_20261225 (TD-360): one look for the same thing on every page. TC-UILOOK-0001…
Parts: stop (the one dialog for every way to stop), rows (Connections: one row per connection), tabs (Analytics: Slippage, Trust and Gap risk)
Run (own port, may run while Scalp is open), from frontend/, on a built frontend:
    PYTHONPATH=../backend python3 uitest/test_ui_one_look.py [--shots FOLDER] [--only stop,rows,tabs]   [CHROME=/path/to/chrome]
"""
import re

from ui_page import NO_ROWS, PHONE, WIDE, Page, check, run, switch

DLG = "[data-testid=stop-dialog]"
RELAY_ON = {"configured": True, "active": True, "relays": [{"host": "203.0.113.9", "active": True}, {"host": "203.0.113.10", "active": False}]}
FORMS = "Enter your Zerodha API key", "Bot token", "Access token", "SSH private key"


def stop(b):
    print("Stop trading: one dialog")
    for path, size, tag in (("/", WIDE, "dash-1440"), ("/", PHONE, "dash-390"), ("/connections", WIDE, "conn-1440"), ("/connections", PHONE, "conn-390")):
        p = Page(b, size, path=path)
        p.pg.locator("[data-testid=stop-trading]").first.click()
        p.pg.wait_for_timeout(300)
        t = p.text(DLG)
        titles = [t.find(x) for x in ("No new trades today", "Pause until I turn it on", "Close everything now")]
        fits = p.pg.evaluate("(s) => { const r = document.querySelector(s + ' > div').getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight; }", DLG)
        check("TC-UILOOK-0001", -1 not in titles and titles == sorted(titles) and "Ends by itself at the start of the next trading day" in t and "until you turn trading on again" in t and fits and switch() is True,
              f"{tag}: Stop trading offers three ways, each says when it ends, and opening it changes nothing", (titles, fits, t))
        p.shot(f"stop-{tag}")
        p.press("Pause trading")
        said = p.text("[data-testid=trading-switch]") if path == "/connections" else p.text("[data-testid=off-notices]")
        check("TC-UILOOK-0002", switch() is False and p.pg.locator(DLG).count() == 0 and said and "paused" in said.lower(), f"{tag}: Pause turns the Trading switch off, and the page says so at once", (switch(), said))
        p.shot(f"paused-{tag}")
        p.pg.locator("[data-testid=stop-trading]").first.click()
        p.pg.wait_for_timeout(300)
        t = p.text(DLG)
        p.pg.locator(DLG).get_by_role("button", name="Turn it on", exact=True).click()
        p.pg.wait_for_timeout(700)
        check("TC-UILOOK-0003", "Trading is paused." in t and "Pause trading" not in t and switch() is True, f"{tag}: while it is paused the dialog says so and turns it on again", (switch(), t))
        end = p.close()
        check("TC-UILOOK-0004", end is True, f"{tag}: no error, no browser pop-up, not wider than the window", end)


    p = Page(b, PHONE, path="/connections", answers={"**/api/guard/status": lambda: (500, {"detail": "starting"})})
    p.press("Stop trading", 300)
    off = [p.pg.locator(DLG).get_by_role("button", name=n, exact=True).is_disabled() for n in ("No new trades today", "Pause trading", "Close everything…")]
    p.press("Pause trading")
    check("TC-UILOOK-0010", off == [True, False, True] and switch() is False, "Connections pauses trading even while the state of the Stop button cannot be read", (off, switch()))
    p.close()


ROW = """(r) => { const s = r.querySelector('[data-testid=conn-state]'), vis = (e) => e.getClientRects().length > 0;
  return { name: r.dataset.conn, tone: r.dataset.tone, state: s.textContent, color: getComputedStyle(s).color, buttons: [...r.querySelectorAll('button')].filter((b) => vis(b) && !b.closest('[data-testid=stop-dialog]') && getComputedStyle(b).borderTopWidth !== '0px').length }; }"""


def rows(b):
    print("Connections: one row per connection")
    want = {"admin": ["Trading", "Zerodha", "Angel One", "Fixed address for orders (order relay)", "Dhan", "Bot", "Restart"], "user": ["Trading", "Zerodha", "Angel One", "Fixed address for orders (order relay)", "Restart"]}
    for level, size, tag in (("admin", WIDE, "admin 1440"), ("user", PHONE, "user 390"), ("user", (900, 700), "user 900")):
        p = Page(b, size, path="/connections", level=level)
        got = p.pg.locator("[data-conn]").evaluate_all(f"(l) => l.map({ROW})")
        names = [r["name"] for r in got]
        red = p.pg.evaluate("() => { const e = document.createElement('i'); e.style.color = 'var(--c-loss)'; document.body.append(e); const c = getComputedStyle(e).color; e.remove(); return c; }")
        old = [w for w in ("SEBI", "April", "Not Configured", "Not configured", "Service Credentials") if w in p.body()]
        check("TC-UILOOK-0005", [n for n in names if n in want[level]] == want[level] and all(r["buttons"] <= 1 for r in got) and not old, f"{tag}: every connection is one row with its name and at most one button, no text from before April", (got, old))
        unused = [r for r in got if r["state"] in ("Not used", "Off", "Both off")]
        check("TC-UILOOK-0006", len(unused) >= 2 and all(r["tone"] == "off" for r in unused) and all(r["color"] != red for r in got), f"{tag}: what is not used is grey, and no state is red", got)
        shut = [w for w in FORMS if p.pg.get_by_placeholder(w).count() or p.pg.get_by_label(w).count()]
        check("TC-UILOOK-0007", not shut, f"{tag}: no form is open before its button was pressed", shut)
        p.shot(f"rows-{tag.replace(' ', '-')}")
        end = p.close()
        check("TC-UILOOK-0004", end is True, f"{tag}: no error, no browser pop-up, not wider than the window", end)

    p = Page(b, PHONE, path="/connections", level="user", zerodha=False, angel=False, answers={"**/api/relay/status": lambda: RELAY_ON})
    z, a, r = (p.text(f"[data-conn='{n}']") for n in ("Zerodha", "Angel One", "Fixed address for orders (order relay)"))
    log = [p.pg.locator(f"[data-conn='{n}']").get_by_role("button", name=w, exact=True).count() for n, w in (("Zerodha", "Log in to Zerodha"), ("Angel One", "Log in"))]
    check("TC-UILOOK-0008", "Signed out" in z and "Signed out" in a and log == [1, 1] and "On" in r and "203.0.113.9, 203.0.113.10 (not answering)" in r, "signed out: the button of the row is the login; the relay names the server that does not answer", (z, a, log, r))
    p.shot("rows-signed-out-390")
    p.close()
    off = {"configured": True, "active": False, "host": "203.0.113.9"}
    p = Page(b, path="/connections", level="user", answers={"**/api/relay/status": lambda: off})
    r = p.text("[data-conn='Fixed address for orders (order relay)']")
    check("TC-UILOOK-0014", "Off" in r and "Orders go out from this computer." in r and "cannot be sent" not in r, "the relay is switched off: the row says so and that orders go out from here", r)
    p.close()
    p = Page(b, path="/connections", level="user", answers={"**/api/relay/status": lambda: RELAY_ON, "**/api/relay/disable": lambda: (500, {"detail": "The relay file could not be written."})})
    p.press("Turn it off")
    p.pg.get_by_role("dialog").get_by_role("button", name="Turn it off", exact=True).click()
    p.pg.get_by_text("The order relay is still on").wait_for(timeout=8000)
    t = p.body()
    check("TC-UILOOK-0015", "The relay file could not be written." in t and "did not answer" not in t, "the relay cannot be switched off: the message gives the app's own reason", t[-600:])
    p.close()
    p = Page(b, path="/connections", level="user", zerodha=None, positions=NO_ROWS)
    check("TC-UILOOK-0009", "Not set up" in p.text("[data-conn=Zerodha]") and p.pg.get_by_label("API key").count() == 1, "a new user: Zerodha is the one row whose form is open", p.text("[data-conn=Zerodha]"))
    p.close()


GAP = {"job_time": "15:20", "settings": {"enabled": True, "telegram": True, "limit": 50000, "moves": [-500, 500]},
       "result": {"ok": True, "ts": "2026-11-17T13:05:00+05:30", "spot": 25492.7, "limit": 50000, "over": True, "worst": {"move": -500, "total": -61250.4}, "notes": [], "skipped": [],
                  "strategies": [{"id": "TMA_V2", "name": "TMA_V2", "lots": 2}, {"id": "IC_V2", "name": "IC_V2", "lots": 1}],
                  "scenarios": [{"move": -500, "by_strategy": {"TMA_V2": -58750, "IC_V2": -2500.4}, "total": -61250.4}, {"move": 500, "by_strategy": {"TMA_V2": 8120, "IC_V2": 0}, "total": 8120}],
                  "legs": [{"strategy_id": "TMA_V2", "symbol": "NIFTY26N2425050PE", "short": True, "qty": 130, "px": 142.1}, {"strategy_id": "IC_V2", "symbol": "NIFTY26N2424000PE", "short": False, "qty": 65, "px": 4.05, "approx": True}]}}
SLIP = {"strategies": {"TMA_V2": {"name": "TMA_V2", "orders": 4, "measured": 4, "units": 520, "slip_rs": 214.5, "per_unit": 0.4125, "median_per_unit": 0.35, "median_ref_age_s": 0.4, "adverse": 3, "avg_delay_s": 1.2, "rejected": 0},
                       "?": {"name": "Order of no strategy", "orders": 1, "measured": 0, "units": 0, "slip_rs": None, "per_unit": None, "median_per_unit": None, "adverse": 0, "rejected": 1}},
        "by_role": {"TMA_V2": {"ENTRY": {"per_unit": 0.5, "measured": 1}, "EXIT": {"per_unit": -0.25, "measured": 3}}}}
FILLS = {"fills": [{"order_id": "1", "day": "2026-11-16", "time": "10:30:04", "strategy_id": "TMA_V2", "name": "TMA_V2", "symbol": "NIFTY26N2425050PE", "leg_role": "ENTRY", "side": "SELL", "filled_qty": 130, "ref": 142.6, "fill": 142.1,
                    "slip_per_unit": 0.5, "slip_rs": 65, "delay_s": 1.1, "status": "COMPLETE"},
                   {"order_id": "2", "day": "2026-11-16", "time": "15:10:00", "strategy_id": "?", "name": "Order of no strategy", "symbol": "NIFTY26N2425050PE", "side": "BUY", "qty": 130, "status": "REJECTED"}]}
VIEW = {"S": {"value": 0.41, "lo": 0.2, "hi": 0.62, "n": 34, "read": "in line"}, "W": {"value": -0.05}}
TRUST = {"running": False, "sources": [{"source": "vps", "label": "VPS", "d_from": "2026-11-02", "d_to": "2026-11-16", "ran_at": "2026-11-16T17:42:00+05:30", "notes": [],
         "summary": {"S": {"TMA_V2": {"CLEAN": VIEW}}, "S_split": {"TMA_V2": {"S_delay": 0.3, "S_spread": 0.11}}, "uncovered": {"BRK_V1": 1}, "kill_days": ["2026-11-10"],
                     "G": {"TMA_V2": {"CLEAN": {"G_per_lot_session": -182.4, "G_lo": -410, "G_hi": 55, "sessions": 11, "live_net": 21400, "bt_net": 23407, "G": -2007, "entry_px": -1200, "charges": 0}}}, "checks": {"TMA_V2": {"sides": 22, "unlinked": 0, "booking_diff": 1, "booking_rs": -65, "odd_print": 0, "no_ref": 0}}}}]}


def tabs(b):
    print("Analytics: Slippage, Trust and Gap risk (admin)")
    answers = {"**/api/gap-risk/now*": lambda: GAP, "**/api/slippage/summary*": lambda: SLIP, "**/api/slippage/fills*": lambda: FILLS, "**/api/trust/summary*": lambda: TRUST,
               "**/api/trust/marks*": lambda: {"marks": [], "calendar": [{"day": "2026-11-12", "strategy": "IC_V2", "clean": "N", "note": "made up"}]}, "**/trades/history*": lambda: []}
    for size, tag in ((WIDE, "1440"), ((1100, 720), "1100")):
        p = Page(b, size, path="/analytics", answers=answers)
        said = {}
        for tab in ("Slippage", "Trust", "Gap risk"):
            p.pg.get_by_text(tab, exact=True).first.click()
            p.pg.wait_for_timeout(500)
            said[tab] = p.body().replace("\xa0", " ")
            p.shot(f"tab-{tab.split()[0].lower()}-{tag}")
        s, t, g = said.values()
        check("TC-UILOOK-0011", all(w in s for w in ("TMA V2", "−₹215", "−₹0.41", "3/4", "entry −₹0.50 a unit over 1 fill · exit +₹0.25 a unit over 3 fills", "Order of no strategy", "Mon 16 Nov", "142.60")) and "TMA_V2" not in s,
              f"{tag}: Slippage: money paid away has a minus and is red, days in words, the strategy by the name an admin sees on the Dashboard, an order of no strategy keeps its text", s[-1500:])
        check("TC-UILOOK-0012", all(w in t for w in ("sessions 2 Nov to 16 Nov", "worked out Mon 16 Nov, 17:42", "₹0.41", "−₹182", "−₹410 to ₹55", "−₹2,007", "TMA V2", "Breaker BRK V1 1 leg", "Kill-button or hand-close sessions: 10 Nov", "12 Nov Icarus IC V2 not clean (made up)")) and "TMA_V2" not in t,
              f"{tag}: Trust: the same amounts, days and names as on every other page", t[-2200:])
        check("TC-UILOOK-0013", all(w in g for w in ("13:05 · NIFTY 25,493 · Timberwolf TMA V2 2 lots · Icarus IC V2 1 lot", "500 points down", "−₹58,750", "−₹61,250", "+₹8,120", "over your limit of ₹50,000", "₹142.10", "₹4.05 (entry price)")) and "TMA_V2" not in g,
              f"{tag}: Gap risk: what the night can cost, in the same words", g[-1500:])
        end = p.close()
        check("TC-UILOOK-0004", end is True, f"{tag}: no error, no browser pop-up, not wider than the window", end)


run(stop, rows, tabs)
