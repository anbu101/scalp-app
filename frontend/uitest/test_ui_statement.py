"""
test_ui_statement.py — STATEMENT_20261224: Analytics counts trades by the day they closed (DEF-247), and its Statement tab
(TD-345). ── UI_TRADES_20261225 ── (TD-359) The paper statement is a tab of Trades. Real browser, BUILT frontend, the REAL /trades/history and /api/statement routes on a throw-away database.
Like test_ui_car.py it may run while Scalp is open: the page is served on a port of its own, and the browser is told to
send :47321 there and every other host nowhere, so the running app is never reached.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_statement.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import random
import re
import socket
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
import app.api.statement_routes as S                                   # noqa: E402
import app.api.trade_history_routes as H                               # noqa: E402

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
_quiet = list(U.app.router.routes)                                     # the real routes go before the quiet catch-alls
U.app.include_router(S.router)
U.app.include_router(H.router)
_real = [r for r in U.app.router.routes if r not in _quiet]
U.app.router.routes[:] = _real + _quiet
TODAY = date(2026, 12, 24)
SEED = 11                                                              # a December with winning and losing days
S._today = lambda: TODAY
IST = timezone(timedelta(hours=5, minutes=30))
PRIVATE = """CREATE TABLE IF NOT EXISTS {} (id INTEGER PRIMARY KEY, mode TEXT, status TEXT, group_id TEXT, direction TEXT,
  tradingsymbol TEXT, instrument_type TEXT, token INTEGER, qty INTEGER, entry_ts INTEGER, entry_price REAL, sl REAL,
  tp REAL, exit_ts INTEGER, exit_price REAL, exit_reason TEXT, pnl REAL, charges REAL, net_pnl REAL, sell_gtt_id TEXT)"""


def at(d, hhmm):
    return int(datetime.combine(d, datetime.strptime(hhmm, "%H:%M").time(), IST).timestamp())


def leg(table, mode, gid, side, qty, ent, ext, t_in, t_out, charges=62.0):
    pnl = None if ext is None else round((ent - ext if side in ("SHORT", "SELL") else ext - ent) * qty, 2)
    U.get_conn().execute(
        f"INSERT INTO {table} (mode,status,group_id,direction,tradingsymbol,instrument_type,token,qty,entry_ts,entry_price,"
        "exit_ts,exit_price,exit_reason,pnl,charges,net_pnl) VALUES (?,?,?,?,'NIFTY26D2925500PE','PE',1,?,?,?,?,?,'EOD',?,?,?)",
        (mode, "OPEN" if ext is None else "CLOSED", gid, side, qty, t_in, ent, t_out, ext, pnl, charges, None if pnl is None else pnl - charges))


def condor(gid, d_in, outs, qty=195):
    """An Icarus condor: [(exit price, day, time)] of its four legs."""
    for i, (ent, (ext, d, hhmm)) in enumerate(zip((142.0, 128.0, 12.0, 11.0), outs)):
        U.get_conn().execute(
            "INSERT INTO trades (trade_id,strategy_id,slot,symbol,token,entry_price,qty,sl_price,tp_price,state,exit_price,exit_reason,"
            "entry_time,exit_time,trade_direction,group_id,trade_class,buy_order_id,tp_mode) VALUES (?,'IC_V2',?,?,1,?,?,0,0,'CLOSED',?,'EOD',?,?,?,?,?,'X','MANUAL')",
            (f"{gid}-{i}", f"IC_{i}", f"NIFTY26D29{(26300, 25700, 26800, 25200)[i]}{'CE' if i % 2 == 0 else 'PE'}", ent, qty, ext,
             at(d_in, "09:20"), at(d, hhmm), "SHORT" if i < 2 else "LONG", gid, f"L{i + 1}"))


def seed():
    c = U.get_conn()
    for t in ("vet_trades", "tma2_trades", "tma_trades"):
        c.execute(PRIVATE.format(t))
    rnd = random.Random(SEED)
    d, n = date(2026, 4, 1), 0
    while d < date(2026, 12, 22):                                      # ordinary days: a win-heavy, bumpy record
        if d.weekday() < 5:
            n += 1
            if n % 3:
                px = 180 + rnd.random() * 60
                leg("tma2_trades", "LIVE", f"T{n}", "SELL", 130, px, px - rnd.gauss(16, 62), at(d, "10:05"), at(d, "14:40"))
                leg("tma2_trades", "LIVE", f"T{n}", "BUY", 130, 9, 6.5, at(d, "10:05"), at(d, "14:40"), 31)
            if n % 4 == 0:
                px = 210 + rnd.random() * 30
                leg("vet_trades", "LIVE", f"V{n}", "SHORT", 65, px, px - rnd.gauss(12, 80), at(d, "13:00"), at(d, "15:20"))
            if n % 2:
                leg("tma2_trades", "PAPER", f"P{n}", "SELL", 65, 150, 150 - rnd.gauss(8, 40), at(d, "11:00"), at(d, "15:10"))
        d += timedelta(days=1)
    condor("G-CARRY", date(2026, 12, 22), [(60.0, date(2026, 12, 23), "11:05"), (101.0, TODAY, "10:10"), (4.0, TODAY, "10:10"), (2.0, TODAY, "10:10")])
    leg("vet_trades", "LIVE", "V-CARRY", "SHORT", 65, 223.0, 186.0, at(date(2026, 12, 23), "14:00"), at(TODAY, "09:25"))   # entered yesterday, closed today
    c.commit()


seed()
U.start(PORT)
from playwright.sync_api import sync_playwright                        # noqa: E402

MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = os.environ.get("CHROME") or (MAC if os.path.exists(MAC) else "/usr/bin/google-chrome")
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else os.environ.get("SHOTS")
SET = U.app_settings_api.SETTINGS_FILE
SET.parent.mkdir(parents=True, exist_ok=True)
U.LICENSE.update(ui_level="user", strategies=["*"])                    # a standard licence: the limited view
fails, N = [], [0]


def check(tc, cond, msg, detail=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + (f"  [{detail}]" if detail != "" and not cond else ""))
    if not cond:
        fails.append(tc)


def open_page(b, w, h, theme, path="/analytics"):
    SET.write_text(json.dumps({"dashboard_layout": "modern", "theme": theme}))
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", device_scale_factor=2 if w < 700 else 1)
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.clock.set_fixed_time("2026-12-24T13:05:00+05:30")
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}'); window.OPENED = []; window.open = (u) => {{ window.OPENED.push(u); return null; }};")
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True)))
    pg.goto(f"http://preview.test:{PORT}/#{path}", wait_until="domcontentloaded")
    pg.get_by_role("button", name="Statement").wait_for(timeout=30000)
    return pg


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        size = pg.viewport_size
        pg.set_viewport_size({"width": size["width"], "height": pg.evaluate("document.documentElement.scrollHeight")})   # whole page, bars at its ends
        pg.wait_for_timeout(200)
        pg.screenshot(path=os.path.join(SHOTS, name + ".png"))
        pg.set_viewport_size(size)


def tab(pg, name):
    pg.get_by_role("button", name=name).click()


def figure(pg, label):
    """the money and the small line of one of the four figures"""
    return pg.locator(f"[data-figure='{label}']").inner_text().split("\n")[1:]


def leg_rows(fr, to):
    """what the real route answers for these days"""
    return H.get_trade_history(from_ts=at(fr, "00:00"), to_ts=at(to, "00:00"), strategy_id=None, day_by="exit", open_now=True)


money = S._rs                                                          # "+₹4,355", the server's own way of writing it


OVER = """() => { const d = document.documentElement, p = document.querySelector('[data-testid=statement]'), w = d.clientWidth;
  const out = d.scrollWidth > w ? ['the page is ' + d.scrollWidth + ' wide'] : [];
  return out.concat([...p.querySelectorAll('*')].filter(e => { const r = e.getBoundingClientRect(); return r.width && (r.right > w + 1 || r.left < -1 || e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX === 'auto'); })
    .slice(0, 4).map(e => e.tagName + ':' + e.textContent.slice(0, 30))); }"""

CLASH = """() => { const out = [];                                       // labels under the bars: cut off, or running into the next one
  document.querySelectorAll('[data-testid=statement] [role=img]').forEach(c => { let end = -1e9;
    c.lastElementChild.childNodes.forEach(x => { const l = x.lastElementChild, g = document.createRange(); g.selectNodeContents(l);
      const r = g.getBoundingClientRect(), b = l.getBoundingClientRect(); if (!r.width) return;
      if (getComputedStyle(l).overflow === 'hidden' && r.width > b.width + 0.5) out.push('cut ' + l.textContent);
      if (r.left < end + 1) out.push('touch ' + l.textContent); end = r.right; }); }); return out; }"""

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])

    print("Analytics by the day trades closed")
    pg = open_page(b, 1440, 900, "dark")
    pg.wait_for_function("(document.querySelector('[data-figure=\"Closed today\"]') || {}).innerText?.includes('charges')", timeout=15000)
    pg.locator("[data-testid=more-open]").click()
    more = lambda: pg.inner_text("[data-testid=more-figures]").replace("\n", " ")
    rows = [r for r in leg_rows(TODAY, TODAY + timedelta(days=1)) if r["state"] == "CLOSED"]
    here, away = [r for r in rows if r["in_range"]], [r for r in rows if not r["in_range"]]
    net = lambda rs_: sum(r["pnl_value"] - r["total_charges"] for r in rs_)
    # today: PE short 27 × 195 = 5,265 · wings −8 and −9 × 195 = −3,315 · Velvet 37 × 65 = 2,405 → 4,355
    # ── UI_SAY_IT_20261225 ── (TD-356) the count is whole trades now (the condor and Velvet's trade), as on the Statement; the money still every leg
    # ── UI_TRADES_20261225 ── (TD-359) the figure at the top is after charges; before charges stands under "More figures"
    check("TC-STMT-0040", figure(pg, "Closed today")[0] == money(net(here)) and figure(pg, "Won and lost")[0] == "2 won, 0 lost" and "Before charges +₹4,355" in more() and "Legs 2 up, 2 down" in more(),
          "Today holds the money of the four legs that closed today, also of positions entered on earlier days: two trades ended today", (figure(pg, "Closed today"), money(net(here)), figure(pg, "Won and lost"), more()))
    pg.locator("[data-trade]", has_text="Icarus").click()
    body = pg.inner_text("body")
    check("TC-STMT-0041", len(away) == 1 and f"{money(net(away))} of this closed on a day outside the chosen dates, not counted above" in body and "Closed today · 2" in body and body.count(" CE 29 Dec") == 2 and body.count(" PE 29 Dec") == 2,
          "a condor closed over two days shows whole, and says what closed on the other day", (money(net(away)), re.findall(r"[^\n]*outside the chosen dates[^\n]*", body)))
    check("TC-STMT-0040", "A closed trade counts on the day it closed, as on the Dashboard." in body, "the page says which day a trade is on")
    shot(pg, "statement-analytics-today-1440-dark")
    pg.get_by_role("button", name="Yesterday", exact=True).click()
    pg.wait_for_function("(document.querySelector('[data-figure=\"Closed yesterday\"]') || {}).innerText?.includes('charges')", timeout=15000)
    check("TC-STMT-0040", figure(pg, "Closed yesterday")[0] == money(net(away)) and "Before charges +₹15,990" in more() and figure(pg, "Won and lost")[0] == "0 won, 0 lost" and "Legs 1 up, 0 down" in more() and "Closed in part yesterday · 1" in pg.inner_text("body"),
          "Yesterday holds the money of the one leg that closed yesterday, and no trade: the condor ended today", (figure(pg, "Closed yesterday"), figure(pg, "Won and lost"), more()))

    print("The Statement tab, standard licence")
    pg.get_by_role("button", name="All", exact=True).click()
    tab(pg, "Statement")
    pg.wait_for_selector("[data-testid=statement-capital]", timeout=15000)
    st = pg.inner_text("[data-testid=statement]")
    want = S.get_statement(month="2026-12", book="LIVE")
    rs = lambda v: ("−" if v < 0 else "+" if v > 0 else "") + "₹" + S._num(v)
    check("TC-STMT-0042", all(x in st for x in ("December 2026, so far", rs(want["summary"]["net"]), rs(want["summary"]["gross"]), "Timberwolf", "Velvet", "Icarus",
          "Financial year, April 2026 to March 2027", rs(want["year"]["total"]["net"]), "Closed trades only")), "the month's figures, the strategies and the year are the server's", st[:300])
    check("TC-STMT-0042", not re.search(r"\b[A-Z]{2,5}\d?_V\d\b|EOD|NIFTY26", st) and pg.get_by_role("button", name="Slippage").count() == 0,
          "a standard licence sees the tab, with codenames only; the admin tabs stay hidden", re.findall(r"\b[A-Z]{2,5}\d?_V\d\b|EOD|NIFTY26", st))
    check("TC-STMT-0043", "Add your capital to see this" in st, "with no capital the rupees show and the return says what to do")
    cap = pg.locator("[data-testid=statement-capital]")
    cap.locator("input[type=date]").fill("2026-04-01")
    cap.get_by_placeholder("25,00,000").fill("abc")
    cap.get_by_role("button", name="Save").click()
    check("TC-STMT-0043", "Type the capital in rupees" in cap.inner_text() and not S._capital()[0], "words instead of an amount are not saved, and it says why")
    cap.get_by_placeholder("25,00,000").fill("25,00,000")
    check("TC-STMT-0043", "= ₹25,00,000" in cap.inner_text(), "the amount typed is read back in Indian grouping")
    cap.get_by_role("button", name="Save").click()
    pg.wait_for_function("document.querySelector('[data-testid=statement]').innerText.includes('on ₹25,00,000')", timeout=10000)
    ret = S.get_statement(month="2026-12", book="LIVE")["summary"]["ret"]
    st = pg.inner_text("[data-testid=statement]")
    check("TC-STMT-0043", f"{abs(ret):.2f}%" in st and "Saved: ₹25,00,000 from 1 Apr 2026." in st and S._capital()[0] == [{"from": "2026-04-01", "amount": 2500000}],
          "saved on this machine; the return appears with the capital it used", (ret, st[:200]))
    cap.locator("input[type=date]").fill("2026-10-01")
    cap.get_by_placeholder("25,00,000").fill("3000000")
    cap.get_by_role("button", name="Save").click()
    pg.wait_for_function("document.querySelector('[data-testid=statement]').innerText.includes('on ₹30,00,000')", timeout=10000)
    shot(pg, "statement-1440-dark")
    pg.get_by_label("Month", exact=True).select_option("2026-09")
    pg.wait_for_function("document.querySelector('[data-testid=statement]').innerText.includes('September 2026 · LIVE')", timeout=10000)
    st = pg.inner_text("[data-testid=statement]")
    check("TC-STMT-0044", "on ₹25,00,000, in force on 1 Sep 2026" in st and "so far" not in st.split("\n")[0].lower(),
          "an earlier month uses the capital of its own first trading day", st[:400])
    pg.evaluate("window.OPENED = []")
    pg.get_by_role("button", name="Download CSV").click()
    pg.get_by_role("button", name="Print / save as PDF").click()
    opened = pg.evaluate("window.OPENED")
    check("TC-STMT-0045", [u.split("/api/")[-1] for u in opened] == ["statement/csv?month=2026-09&book=LIVE", "statement/print?month=2026-09&book=LIVE"],
          "CSV and print open the month and the trades on the screen, in the browser", opened)
    for above in ("This month", "Timberwolf", "All", "All strategies"):          # the page's own dates and strategies, then another tab and back
        if above in ("Timberwolf", "All strategies"):
            pg.locator("[data-testid=strat-open]").click()
            pg.locator("[data-testid=strat-tabs]").get_by_role("button", name=above, exact=True).click()
        else:
            pg.get_by_role("button", name=above, exact=True).click()
        pg.wait_for_timeout(300)
        pg.wait_for_selector("[data-testid=statement]", timeout=15000)
    tab(pg, "Monthly")
    tab(pg, "Statement")
    pg.wait_for_selector("[data-testid=statement]", timeout=15000)
    st = pg.inner_text("[data-testid=statement]")
    check("TC-STMT-0048", "September 2026 · LIVE" in st, "changing the dates or strategies above, or the tab, keeps the month chosen here", st.split("\n")[0])
    pg.route("**/api/statement?**", lambda r: r.fulfill(status=500, body="Internal Server Error"))
    pg.get_by_label("Month", exact=True).select_option("2026-10")
    pg.wait_for_function("document.querySelector('[data-testid=statement]').innerText.includes('could not be loaded')", timeout=10000)
    check("TC-STMT-0049", pg.get_by_role("button", name="Download CSV").is_disabled() and pg.get_by_role("button", name="Print / save as PDF").is_disabled(),
          "while the month chosen has not loaded, the CSV and print buttons wait, so they never give another month")
    pg.unroute("**/api/statement?**")
    pg.get_by_role("button", name="Try again").click()
    pg.wait_for_function("document.querySelector('[data-testid=statement]').innerText.includes('October 2026 · LIVE')", timeout=10000)
    check("TC-STMT-0049", pg.get_by_role("button", name="Download CSV").is_enabled(), "and work again once it has")
    cap.get_by_role("button", name="Remove").first.click()
    pg.wait_for_function("document.querySelector('[data-testid=statement-capital]').innerText.includes('Removed: ₹30,00,000 from 1 Oct 2026.')", timeout=10000)
    check("TC-STMT-0043", [e["from"] for e in S._capital()[0]] == ["2026-04-01"], "a line can be removed, and the page says which")
    check("TC-STMT-0046", pg.evaluate(OVER) == [] and pg.errors == [], "1440 px: nothing runs off the page, no script errors", (pg.evaluate(OVER), pg.errors))
    pg.context.close()

    print("The paper statement, on Trades")
    pap = S.get_statement(month="2026-09", book="PAPER")
    for w, h in ((1440, 900), (390, 844)):
        pg = open_page(b, w, h, "dark", "/paper-trades")
        tab(pg, "Statement")
        pg.wait_for_selector("[data-testid=statement-capital]", timeout=15000)
        pg.get_by_label("Month", exact=True).select_option("2026-09")
        pg.wait_for_function("document.querySelector('[data-testid=statement]').innerText.includes('September 2026 · Paper')", timeout=10000)
        st = pg.inner_text("[data-testid=statement]")
        check("TC-STMT-0044", rs(pap["summary"]["net"]) in st and "Velvet" not in st, f"{w} px: Paper is its own statement: paper trades only")
        check("TC-STMT-0046", pg.evaluate(OVER) == [] and pg.errors == [], f"{w} px, Trades: nothing runs off the page, no script errors", (pg.evaluate(OVER), pg.errors))
        shot(pg, f"statement-paper-{w}")
        pg.context.close()

    for w, h, theme in ((1440, 900, "light"), (390, 844, "dark"), (390, 844, "light")):
        pg = open_page(b, w, h, theme)
        tab(pg, "Statement")
        pg.wait_for_selector("[data-testid=statement-capital]", timeout=15000)
        pg.wait_for_timeout(400)
        over = pg.evaluate(OVER)
        check("TC-STMT-0046", over == [] and pg.errors == [], f"{w} px, {theme}: nothing runs off the page, no script errors", (over, pg.errors))
        shot(pg, f"statement-{w}-{theme}")
        if w == 390:                                                       # every weekday of a month traded, lakhs a day
            full = json.loads(json.dumps(want))
            wk = [d for d in (date(2026, 12, 1) + timedelta(days=i) for i in range(31)) if d.weekday() < 5]
            full["days"] = [dict(want["days"][i % 13], day=d.isoformat(), label=f"{d:%a} {d.day} Dec", net=want["days"][i % 13]["net"] * 9) for i, d in enumerate(wk)]
            pg.route("**/api/statement?**", lambda r: r.fulfill(json=full))
            pg.get_by_label("Month", exact=True).select_option("2026-11")     # read it again
            pg.get_by_label("Month", exact=True).select_option("2026-12")
            pg.wait_for_function("document.querySelector('[data-testid=statement]').innerText.includes('Thu 31 Dec')", timeout=10000)
            clash = pg.evaluate(CLASH)
            check("TC-STMT-0046", clash == [], f"{w} px, {theme}: a full month's day numbers under the bars are whole and apart", clash)
            shot(pg, f"statement-{w}-{theme}-full-month")
        pg.context.close()

    big = json.loads(json.dumps(want))                                     # lakhs a day on the narrowest phones in use
    for r in big["days"] + big["strategies"] + big["year"]["rows"] + [big["year"]["total"], big["summary"]]:
        for k in ("gross", "charges", "net", "run"):
            r[k] = r.get(k, 0) * 9
    for w in (360, 375):
        pg = open_page(b, w, 740, "dark")
        pg.route("**/api/statement?**", lambda r: r.fulfill(json=big))
        tab(pg, "Statement")
        pg.wait_for_selector("[data-testid=statement-capital]", timeout=15000)
        pg.wait_for_timeout(400)
        over, clash = pg.evaluate(OVER), pg.evaluate(CLASH)
        check("TC-STMT-0050", over == [] and clash == [], f"{w} px, lakhs a day: no column cut off, no label under the bars runs into the next", (over, clash))
        shot(pg, f"statement-{w}-lakhs")
        pg.context.close()

    print("The print page")
    ctx = b.new_context(viewport={"width": 900, "height": 1200})
    pg = ctx.new_page()
    pg.add_init_script("window.PRINTED = 0; window.print = () => { window.PRINTED++; };")
    pg.goto(f"http://preview.test:{PORT}/api/statement/print?month=2026-12&book=LIVE")
    pg.wait_for_function("window.PRINTED === 1", timeout=5000)
    shot(pg, "statement-print")
    pdf = pg.pdf(prefer_css_page_size=True)
    pages = len(re.findall(rb"/Type\s*/Page\b(?!s)", pdf))
    if SHOTS:
        with open(os.path.join(SHOTS, "statement-print.pdf"), "wb") as f:
            f.write(pdf)
    check("TC-STMT-0047", pages in (1, 2) and rs(want["summary"]["net"]) in pg.inner_text("body"), "the print page asks to print by itself and fits on one or two A4 sheets", pages)
    pg.emulate_media(media="print")
    check("TC-STMT-0047", not pg.get_by_role("button").is_visible(), "its button is not on the paper")
    b.close()

print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
sys.exit(1 if fails else 0)
