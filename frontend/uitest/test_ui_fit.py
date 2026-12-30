"""
test_ui_fit.py — UI_FIT_20261225 (TD-357, package 2 of the UI review): the app fits every window it is opened in.
The header and the bottom bar stay on one line at every width, for every kind of user and in every state; the optional pages stand
under "More" in a small window; on the phone the bell has a place of its own, the names are the computer's, and Backtest stays away.
Runs beside an open Scalp (a port of its own, see ui_page.py).

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_fit.py [--shots FOLDER] [--only wide,states,more,phone,bell,closed,words,narrow]   [CHROME=/path/to/chrome]
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ui_page import Page, check, FLEET, PHONE, run, U   # noqa: E402

PLAIN = {"dashboard_layout": "modern", "theme": "dark", "show_account_balance": True}
ALL_PAGES = {**PLAIN, "pages": {"backtest": True, "crypto_lab": True, "fleet": True}}
RICH = {"net": 2145000}
# a very good day: the longest figures the header and the bar have to carry
BIG = {"open": [{"tradingsymbol": "NIFTY26NOV25500CE", "pnl": 118650.4}], "closed": [{"tradingsymbol": "NIFTY26NOV25600CE", "pnl": 124305}],
       "totals": {"realised": 124305, "unrealised": 118650.4, "total": 242955.4}, "accounts": {"zerodha": {"ok": True}}}
LAY = """() => {
  const box = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom].map((v) => Math.round(v * 10) / 10) };
  const head = document.querySelector('[data-testid=nav-bar]'), bar = document.querySelector('[data-testid=status-bar]');
  const parts = [...head.children].map(box), one = [...bar.children].map(box);
  const menu = [...document.querySelectorAll('[data-testid=nav-menu] > *')];
  return { page: document.documentElement.scrollWidth - innerWidth, head: head.scrollWidth - head.clientWidth, bar: bar.scrollWidth - bar.clientWidth,
    touching: parts.slice(1).filter((p, i) => p[0] < parts[i][1] - 0.5).length, right: Math.max(...parts.map((p) => p[1])) - innerWidth,
    lines: one.filter((b) => b[3] - b[2] > 28.5).length, wrapped: [...document.querySelectorAll('[data-testid=nav-bar] a, [data-testid=nav-bar] button, [data-testid=nav-state]')].filter((e) => e.getBoundingClientRect().height > 40).length,
    menu: menu.map((e) => e.innerText.replace(/\\s+/g, ' ').trim()), state: document.querySelector('[data-testid=nav-state]').innerText.trim(),
    text: bar.innerText.replace(/\\s+/g, ' ').trim() } }"""
WIDTHS = (768, 820, 900, 1000, 1100, 1180, 1280, 1366, 1400, 1440, 1536, 1560, 1680, 1920)
FITS = {"page": 0, "head": 0, "bar": 0, "touching": 0, "lines": 0, "wrapped": 0}


def desk(b, level="admin", settings=ALL_PAGES, width=1440, height=720, **state):
    state.setdefault("positions", BIG)
    answers = {"**/api/app/settings": lambda: {**settings, "settings": settings}, "**/zerodha/funds": lambda: RICH if state.get("zerodha", True) else {"connected": False},
               "**/api/acc2/funds": lambda: {"available": 1830500} if state.get("angel") else {}, "**/system/version": lambda: {"current_version": "12.0.121"},
               "**/system/license": lambda: dict(U.LICENSE, status="VALID", valid=True, license_expires_at=state.get("ends", "2027-06-30"))}
    return Page(b, (width, height), level=level, answers={**answers, **state.pop("more", {})}, **{k: v for k, v in state.items() if k != "ends"})


def measure(p, widths, height=720):
    out = {}
    for w in widths:
        p.pg.set_viewport_size({"width": w, "height": height})
        p.pg.wait_for_timeout(120)
        out[w] = p.pg.evaluate(LAY)
        if any(out[w][k] > 0 for k in FITS):   # a busy computer may not have drawn the new size yet: what counts is what stays
            p.pg.wait_for_timeout(1000)
            out[w] = p.pg.evaluate(LAY)
    return out


def bad(got):
    return {w: {k: g[k] for k in FITS if g[k] > 0} for w, g in got.items() if any(g[k] > 0 for k in FITS)}


def wide(b):
    print("One line at every width")
    for who, kw in {"admin, every page, two brokers": dict(angel=True), "admin, one broker": {}, "standard user, two brokers": dict(level="user", settings=PLAIN, angel=True),
                    "standard user, one broker": dict(level="user", settings=PLAIN)}.items():
        p = desk(b, **kw)
        got = measure(p, WIDTHS)
        check("TC-UIFIT-0001", bad(got) == {}, f"{who}: from {WIDTHS[0]} to {WIDTHS[-1]} px nothing is wider than the window, nothing overlaps, nothing breaks into two lines", bad(got))
        if "every page" in who:
            m = {w: got[w]["menu"] for w in (1100, 1440, 1920)}
            check("TC-UIFIT-0002", m[1100][-1] == "More ▾" and m[1100][:3] == ["Dashboard", "Analytics", "Trades"] and "Settings" in m[1100] and "Connections" in m[1100],
                  "1100 px, the size the app opens in: words without icons, the optional pages under More", m[1100])
            check("TC-UIFIT-0003", not any("More" in x for x in m[1920]) and len(m[1920]) == 8 and any(x.endswith(" D") or x.endswith(" A") for x in m[1920]), "1920 px: all eight pages, icons and key letters as before", m[1920])
            for w in (1100, 1440):
                p.pg.set_viewport_size({"width": w, "height": 720})
                p.shot(f"header-{w}")
        end = p.close()
        check("TC-UIFIT-0004", end is True, f"{who}: no script error", end)


def states(b):
    print("One line in every state")
    few = (768, 900, 1100, 1280, 1400, 1440, 1560)
    for what, kw, word in (("trading paused", dict(angel=True, trading=False), "TRADING PAUSED"), ("Zerodha signed out", dict(angel=True, zerodha=False), "ZERODHA SIGNED OUT"),
                           ("both brokers signed out", dict(angel=False, zerodha=False), "SIGNED OUT"), ("the licence ends in three days", dict(angel=True, ends="2026-11-20"), "ends in 3 days"),
                           ("a holiday", dict(angel=True, trading_day=False), "Market holiday")):
        p = desk(b, **kw)
        got = measure(p, few)
        said = {w: word.lower() in (g["state"] + " " + g["text"]).lower() for w, g in got.items()}
        check("TC-UIFIT-0005", bad(got) == {} and all(said.values()), f"{what}: one line at every width, and it is said at every width", (bad(got), said, got[1100]["text"]))
        if what.startswith("both"):
            p.pg.set_viewport_size({"width": 1100, "height": 720})
            p.shot("header-signed-out-1100")
        if what.startswith("the licence"):
            check("TC-UIFIT-0006", "LICENSE ENDS IN 3 DAYS" in got[1440]["text"].upper(), "the licence stands in the bottom bar in its last two weeks", got[1440]["text"])
        p.close()
    p = desk(b, angel=True)
    t = measure(p, (1100, 1440))
    check("TC-UIFIT-0006", all("LICENSE" not in g["text"].upper() for g in t.values()), "and not before", t[1440]["text"])
    check("TC-UIFIT-0007", "v12.0.121" in t[1440]["text"] and "v12.0.121" in t[1100]["text"], "the app version stands there at 1440 and at 1100 (DEF-144)", (t[1100]["text"], t[1440]["text"]))
    check("TC-UIFIT-0008", all(re.search(r"CLOSED \+₹1,24,305 OPEN \+₹1,18,650 TODAY \+₹2,42,955", g["text"].upper()) for g in t.values()), "today's money in the Dashboard's words: Closed, Open, Today", t[1100]["text"])
    p.close()


def more(b):
    print("The pages under More")
    p = desk(b, width=1100)
    btn, box = p.pg.locator("[data-testid=nav-more]"), p.pg.locator("[data-testid=nav-more-list]")
    btn.click()
    names = box.locator("a").all_inner_texts()
    p.shot("more-1100")
    p.pg.keyboard.press("Escape")
    esc = box.count()
    btn.click()
    p.pg.mouse.click(300, 400)
    out = box.count()
    btn.click()
    box.get_by_text("Crypto Lab").click()
    p.pg.wait_for_timeout(300)
    check("TC-UIFIT-0010", names == ["Backtest", "Crypto Lab", "Fleet"] and (esc, out) == (0, 0), "More opens a list of the three pages; Esc or a press beside it closes it", (names, esc, out))
    check("TC-UIFIT-0011", p.pg.url.endswith("#/crypto-lab") and box.count() == 0 and btn.inner_text().startswith("Crypto Lab"), "a press opens the page, and the button carries its name", (p.pg.url, btn.inner_text()))
    p.pg.locator("body").click(position={"x": 5, "y": 300})
    p.pg.keyboard.press("d")
    p.pg.wait_for_timeout(300)
    home = p.pg.url
    p.pg.keyboard.press("y")
    p.pg.wait_for_timeout(300)
    check("TC-UIFIT-0012", home.endswith("#/") and p.pg.url.endswith("#/crypto-lab"), "the key Y opens the Crypto Lab, as its letter in the menu says", (home, p.pg.url))
    check("TC-UIFIT-0013", p.close() is True, "no script error")
    p = desk(b, level="user", settings=PLAIN)
    p.pg.locator("body").click(position={"x": 5, "y": 300})
    seen = []
    for key in "ybf":
        p.pg.keyboard.press(key)
        p.pg.wait_for_timeout(200)
        seen.append(p.pg.url.split("#")[1])
    check("TC-UIFIT-0014", seen == ["/"] * 3 and p.pg.locator("[data-testid=nav-more]").count() == 0, "a standard user has no More, and the letters of those pages do nothing", seen)
    p.close()


# what lies under the phone's bell: words, buttons, fields (the bell's own parts apart)
UNDER = """() => { const bell = document.querySelector('[data-testid=phone-bell]'), b = bell.querySelector('button').getBoundingClientRect(), out = [];
  const range = document.createRange();
  for (const e of document.querySelectorAll('#root *')) {
    if (bell.contains(e) || e.contains(bell)) continue;
    const boxes = /^(BUTTON|A|INPUT|SELECT)$/.test(e.tagName) ? [e.getBoundingClientRect()] : [...e.childNodes].filter((n) => n.nodeType === 3 && n.data.trim()).flatMap((n) => { range.selectNodeContents(n); return [...range.getClientRects()] });
    if (boxes.some((r) => r.width && r.right > b.left + 1 && r.left < b.right - 1 && r.bottom > b.top + 1 && r.top < b.bottom - 1)) out.push(e.tagName + ' ' + (e.innerText || e.value || '').slice(0, 40)) }
  return { under: out, top: Math.round(b.top), right: Math.round(innerWidth - b.right), high: Math.round(b.height) } }"""
UPDATE = {"**/system/version": lambda: {"current_version": "12.0.120", "latest_version": "12.0.121", "update_available": True}}


def phone(b):
    print("The phone")
    for level, settings in (("admin", ALL_PAGES), ("user", PLAIN)):
        for w in (360, 390, 430):
            p = desk(b, level=level, settings=settings, width=w, height=844)
            tabs = p.pg.locator("nav a").all_inner_texts()
            tabs = [t.split("\n")[-1] for t in tabs]
            strip = p.text("[data-testid=phone-pnl]")
            fit = p.pg.evaluate("() => [...document.querySelectorAll('nav a span:last-child, [data-testid=phone-pnl] > span')].map((e) => { const r = e.getBoundingClientRect(); return [e.innerText, r.left, r.right, r.height] }).filter((r) => r[1] < 0 || r[2] > innerWidth || r[3] >= 24)")
            check("TC-UIFIT-0020", tabs == ["Dashboard", "Analytics", "Trades", "Settings", "Connections"] + (["Fleet"] if level == "admin" else []) and fit == [],
                  f"{level} {w}: the tab bar has the computer's names, each on one line inside the screen", (tabs, fit))
            check("TC-UIFIT-0021", strip == ("Closed +₹1.24L Open +₹1.19L Today +₹2,42,955" if w == 360 else "Closed +₹1,24,305 Open +₹1,18,650 Today +₹2,42,955"),
                  f"{level} {w}: the line above it says Closed, Open, Today{' (two short figures on a narrow phone, today in full)' if w == 360 else ''}", strip)
            if w == 390:
                p.shot(f"phone-{level}")
            p.close()

    p = desk(b, width=390, height=844, more={"**/api/relay/status": lambda: {"configured": True, "active": True, "relays": [], "relay_ip": "10.0.0.1"}})
    p.pg.evaluate("() => { location.hash = '#/connections' }")
    p.press("Turn it off", 400)
    got = p.pg.locator("[data-testid=ask] button").evaluate_all("(l) => l.map((e) => { const r = e.getBoundingClientRect(); return [e.dataset.testid, r.left, r.right, r.top, r.bottom].map((v) => typeof v === 'number' ? Math.round(v) : v) })")
    main, back = sorted(got, key=lambda g: g[3]) if len(got) == 2 else (None, None)
    check("TC-UIFIT-0031", main and main[0] == "ask-off" and back[0] == "ask-cancel" and main[4] <= back[3] and all(g[4] - g[3] >= 44 and g[1] >= 0 and g[2] <= 390 and g[4] <= 844 and g[2] - g[1] > 280 for g in got),
          "a question on the phone: one answer under the other, each 44 px high and as wide as the window, the main one first", got)
    p.shot("ask-phone")
    p.close()



def bell(b):
    print("The phone's bell")
    for level, settings in (("admin", ALL_PAGES), ("user", PLAIN)):
        for w in (375, 390):
            for news in ({}, UPDATE):
                p = desk(b, level=level, settings=settings, width=w, height=844, more=news)
                got, own = {}, lambda: p.pg.evaluate(UNDER)
                for path in ("/", "/analytics", "/paper-trades", "/settings", "/connections", "/setup") + (("/fleet", "/crypto-lab") if level == "admin" else ()):
                    p.pg.evaluate("(h) => { location.hash = h }", "#" + path)
                    p.pg.wait_for_timeout(450)
                    got[path] = own()
                    if news and w == 390 and path in ("/", "/settings"):
                        p.shot(f"bell-{level}{path.replace('/', '-')}")
                places = {(g["top"], g["right"]) for g in got.values()}
                check("TC-UIFIT-0024", all(g["under"] == [] for g in got.values()) and len(places) == 1, f"{level} {w}{', an update offered' if news else ''}: nothing lies under the bell on any page, and it stands in one place", got)
                if news:
                    p.pg.get_by_title("Dismiss until next launch").click(timeout=3000)
                    p.pg.wait_for_timeout(200)
                    check("TC-UIFIT-0025", p.pg.get_by_title("Dismiss until next launch").count() == 0 and p.pg.locator("[data-testid=bell-panel]").count() == 0, f"{level} {w}: the X of the update line closes that line, not the bell")
                p.close()


DAY = 1794886200                                                       # 17 Nov 2026, 09:00 IST


def spread(gid, day, reason, sold, hedge):
    """A closed spread as /api/tma2/trades sends it: the sold leg and its hedge."""
    t0, t1, q = DAY - day * 86400 + 3600, DAY - day * 86400 + 9000, 130
    return [{"id": gid * 2 + i, "mode": "LIVE", "status": "CLOSED", "group_id": f"G{gid}", "direction": side, "tradingsymbol": sym, "instrument_type": "CE", "qty": q, "lots": 2, "lot_size": 65, "entry_ts": t0, "entry_price": a,
             "exit_ts": t1, "exit_price": z, "exit_reason": reason, "pnl": round((a - z if side == "SELL" else z - a) * q, 2), "charges": 60.0, "net_pnl": round((a - z if side == "SELL" else z - a) * q, 2) - 60, "condition": "E1"}
            for i, (side, sym, a, z) in enumerate((("SELL", "NIFTY26N2425050CE", *sold), ("BUY", "NIFTY26N2426100CE", *hedge)))]


def closed(b):
    print("Closed positions on the Dashboard")
    rows = spread(1, 0, "TP", (191.4, 142.1), (12.6, 9.1)) + spread(2, 1, "SL", (150, 180.5), (10, 14.2))
    for level, settings, w in (("admin", ALL_PAGES, 390), ("user", PLAIN, 360), ("admin", ALL_PAGES, 1100)):
        p = desk(b, level=level, settings=settings, width=w, height=844, more={"**/api/tma2/trades*": lambda: {"trades": rows}, "**/api/tma2/status": lambda: {"open_legs": 0, "diag": {}, "group": None}})
        cards = p.pg.locator("[data-testid=closed-card]")
        for i in range(cards.count()):                                     # ── CLOSED_LIKE_TRADES_20261230 ── a press unfolds the legs
            cards.nth(i).click()
        got = [re.sub(r"\s+", " ", t) for t in cards.all_inner_texts()]
        if w > 700:
            check("TC-UIFIT-0029", got == [] and p.pg.get_by_text("Closed positions · today and recent").count() == 1 and p.pg.locator("th", has_text=re.compile("How it ended", re.I)).count() == 1, "a computer keeps the table", got)
            row = re.sub(r"\s+", " ", p.pg.locator("tr[data-closed]", has_text="Target reached").first.inner_text())
            check("TC-UIFIT-0032", all(x in row for x in ("Call spread", "25,050 CE 24 Nov", "+₹5,834")) and "NIFTY26N24" not in row, "the closed positions name contracts and reasons in the words of the panel above", row)
        else:
            wide_ = cards.evaluate_all("(l) => l.flatMap((c) => [...c.querySelectorAll('*')]).filter((e) => e.getBoundingClientRect().right > innerWidth).length")
            why = ("Target reached", "Stop hit") if level == "admin" else ("lots", "lots")   # ── UI_SAY_IT_20261225 ── (TD-356) a standard licence reads no reason and no "hedge"
            check("TC-UIFIT-0028", len(got) == 2 and wide_ == 0 and (level == "admin" or not re.search("CLOSED|hedge|stop|target", " ".join(got))) and all(x in got[0] for x in ("25,050 CE 24 Nov", "26,100 CE", "Sold", "+₹5,834", why[0], "2 lots", "191.40 → 142.10", "charges ≈₹120")) and all(x in got[1] for x in ("−₹3,539", why[1], "16 Nov")),
                  f"{level} {w}: each closed position is a card with its net on the right, then when and why it closed, prices and charges, all inside the screen", (got, wide_))
            if got:
                cards.first.scroll_into_view_if_needed()
                p.shot(f"closed-{level}-{w}")
        p.close()


def words(b):
    print("Small things")
    # Backtest is not for the phone
    p = desk(b, width=390, height=844, path="/backtest")
    at = p.pg.url.split("#")[1]
    p.pg.set_viewport_size({"width": 844, "height": 390})
    p.pg.wait_for_timeout(300)
    items = p.pg.locator("nav a").all_inner_texts()
    check("TC-UIFIT-0022", at == "/" and not any("Backtest" in x for x in items), "a phone that opens Backtest's address gets the Dashboard, and held sideways it has no Backtest in the menu", (at, items))
    p.close()
    # the version, where the bottom bar has no room for it
    for level, size in (("admin", PHONE), ("user", PHONE), ("admin", (1100, 720)), ("user", (1100, 720))):
        p = Page(b, size, level=level, path="/settings", answers={"**/system/version": lambda: {"current_version": "12.0.121"}})
        p.pg.get_by_text("App Settings").first.click()
        p.pg.wait_for_timeout(500)
        line = p.pg.locator("[data-testid=app-version]")
        got = line.all_inner_texts()
        p.shot(f"version-{level}-{size[0]}")
        check("TC-UIFIT-0030", got == ["Scalp Terminal v12.0.121"], f"{level} {size[0]}: the App settings end with the app version", got)
        p.close()
    line = "[data-testid=nav-bar] + div > div"
    p = desk(b)
    full = p.pg.evaluate("(s) => parseFloat(document.querySelector(s).style.width)", line)
    p.trading_day = False
    p.tick(31000)
    p.tick(31000)
    check("TC-UIFIT-0026", 50 < full < 65 and p.pg.evaluate("(s) => parseFloat(document.querySelector(s).style.width)", line) == 0, "the thin line under the header follows the trading day, and stays empty on a holiday", full)
    p.close()
    p = desk(b, path="/setup", more={"**/api/setup/status": lambda: {"needed": True, "is_admin": False, "is_vps": False, "kite": {}, "telegram": {}, "redirect_url": "http://127.0.0.1/zerodha/callback", "public_ip": "203.0.113.7", "steps": {}}})
    hints = p.pg.locator("[data-testid=setup-hint]")
    looks = hints.evaluate_all("(l) => l.map((e) => [e.innerText, getComputedStyle(e).borderTopWidth])")
    p.shot("setup-1")
    check("TC-UIFIT-0027", looks == [["Any name, for example Scalp", "0px"], ["Leave it empty", "0px"]], "Setup, step 1: the two answers to type at Kite do not look like fields to fill in here", looks)
    p.close()


def narrow(b):
    print("A computer with a narrow window")
    p = desk(b, width=1200, path="/backtest")
    p.pg.wait_for_selector("text=Compare Runs", timeout=20000)
    p.pg.set_viewport_size({"width": 700, "height": 800})
    p.pg.wait_for_timeout(300)
    kept = p.pg.url.split("#")[1], p.pg.get_by_text("Compare Runs").count()
    p.pg.reload()
    p.pg.wait_for_selector("nav a", timeout=60000)
    p.pg.wait_for_timeout(800)
    again = p.pg.url.split("#")[1], p.pg.get_by_text("Compare Runs").count()
    check("TC-UIFIT-0023", kept == ("/backtest", 1) and again == ("/backtest", 1), "a computer keeps Backtest however narrow its window is made", (kept, again))
    p.close()


if __name__ == "__main__":
    run(wide, states, more, phone, bell, closed, words, narrow)
