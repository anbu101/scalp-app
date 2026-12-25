"""
test_ui_trades.py — UI_TRADES_20261225 (TD-359): Trades (paper trades only) and Analytics (live trades only) in one look. Real browser,
BUILT frontend, the REAL /paper_trades, /trades/history and /api/statement routes on a throw-away database with a made-up book, April to
17 November 2026. Like test_ui_car.py it may run while Scalp is open: the page is served on a port of its own, and the browser is told to
send :47321 there and every other host nowhere, so the running app is never reached.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_trades.py [--shots FOLDER] [--only trades,analytics,phone,themes,answers,many]   [CHROME=/path/to/chrome]

Every part takes less than a minute. What the two pages count and write is held by frontend/scripts/test_trades_pages.mjs; here: what a
browser draws, what the real routes send, and that the counts are the Statement's.
"""
import csv
import io
import json
import os
import re
import socket
import sys
import time
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
from app.license import license_state                                  # noqa: E402
import app.api.paper_trades_routes as P                                # noqa: E402
import app.api.statement_routes as S                                   # noqa: E402
import app.api.trade_history_routes as H                               # noqa: E402
from calm_fixture import MARKET                                        # noqa: E402

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
_quiet = list(U.app.router.routes)                                     # the real routes go before the quiet catch-alls
for _r in (P, S, H):
    U.app.include_router(_r.router)
U.app.router.routes[:] = [r for r in U.app.router.routes if r not in _quiet] + _quiet

IST = timezone(timedelta(hours=5, minutes=30))
TODAY, MONDAY = date(2026, 11, 17), date(2026, 11, 16)                 # a Tuesday; the pages stand at 13:05
S._today = lambda: TODAY
TABLE = {"TMA_V2": "tma2_trades", "VET_V1": "vet_trades"}              # these two keep a table of their own
IN_PAPER = {"ORB_V1", "EMC_V1", "BRK_V1"}                              # these three keep their LIVE rows in paper_trades too
PRIVATE = """CREATE TABLE IF NOT EXISTS {} (id INTEGER PRIMARY KEY, mode TEXT, status TEXT, group_id TEXT, direction TEXT,
  tradingsymbol TEXT, instrument_type TEXT, token INTEGER, qty INTEGER, entry_ts INTEGER, entry_price REAL, sl REAL,
  tp REAL, exit_ts INTEGER, exit_price REAL, exit_reason TEXT, pnl REAL, charges REAL, net_pnl REAL, sell_gtt_id TEXT)"""
SEQ = [0]


def at(d, hhmm):
    return int(datetime.combine(d, datetime.strptime(hhmm, "%H:%M").time(), IST).timestamp())


def leg(sid, book, gid, side, symbol, qty, ent, ext, t_in, t_out=None, why=None, sl=0, tp=0, charges=60.0):
    """One leg, written where the app writes it. ext None = still open."""
    SEQ[0] += 1
    n, c, done = SEQ[0], U.get_conn(), ext is not None
    pnl = round((ent - ext if side == "SHORT" else ext - ent) * qty, 2) if done else None
    paid, net, state = (charges, round(pnl - charges, 2), "CLOSED") if done else (None, None, "OPEN")
    if sid in TABLE:
        c.execute(f"INSERT INTO {TABLE[sid]} (mode,status,group_id,direction,tradingsymbol,instrument_type,token,qty,entry_ts,entry_price,sl,tp,exit_ts,"
                  "exit_price,exit_reason,pnl,charges,net_pnl) VALUES (?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?,?,?)",
                  (book, state, gid, {"SHORT": "SELL", "LONG": "BUY"}[side], symbol, symbol[-2:], qty, t_in, ent, sl or None, tp or None, t_out, ext, why, pnl, paid, net))
    elif book == "PAPER" or sid in IN_PAPER:
        c.execute("INSERT INTO paper_trades (paper_trade_id,strategy_name,trade_mode,symbol,token,side,entry_time,entry_price,candle_ts,sl_price,tp_price,rr,"
                  "lots,lot_size,qty,exit_time,exit_price,exit_reason,pnl_value,total_charges,net_pnl,state,created_at,group_id,trade_class,trade_direction)"
                  " VALUES (?,?,?,?,1,?,?,?,?,?,?,1,?,65,?,?,?,?,?,?,?,?,?,?,'L1',?)",
                  (f"P{n}", sid, book, symbol, symbol[-2:], t_in, ent, t_in, sl, tp, qty // 65, qty, t_out, ext, why, pnl, paid, net, state, t_in, gid, side))
    else:
        c.execute("INSERT INTO trades (trade_id,strategy_id,slot,symbol,token,entry_price,qty,sl_price,tp_price,state,exit_price,exit_reason,entry_time,"
                  "exit_time,trade_direction,group_id,trade_class,buy_order_id,tp_mode) VALUES (?,?,?,?,1,?,?,?,?,?,?,?,?,?,?,?,'L1','X','MANUAL')",
                  (f"T{n}", sid, f"slot{n}", symbol, ent, qty, sl, tp, "CLOSED" if done else "PROTECTED", ext, why, t_in, t_out, side, gid))


def condor(gid, t_in, outs, t_out=None):
    """Icarus, live: two sold and two bought legs"""
    for (side, name, ent), ext in zip((("SHORT", "25450CE", 96.0), ("SHORT", "24800PE", 88.0), ("LONG", "26300CE", 9.5), ("LONG", "23900PE", 11.0)), outs):
        leg("IC_V2", "LIVE", gid, side, "NIFTY26N24" + name, 195, ent, ext, t_in, t_out if ext is not None else None, "NEXT_OPEN" if ext is not None else None)


def seed():
    c, today, monday = U.get_conn(), lambda t: at(TODAY, t), lambda t: at(MONDAY, t)
    for t in TABLE.values():
        c.execute(PRIVATE.format(t))
    w = "NIFTY26N24"
    # paper: open now
    for side, name, ent in (("SHORT", "25700CE", 60.0), ("SHORT", "24600PE", 62.0), ("LONG", "26800CE", 4.1), ("LONG", "23500PE", 4.1)):
        leg("TSG_V1", "PAPER", "S-NOW", side, w + name, 650, ent, None, today("09:16"))
    leg("TMA_V2", "PAPER", "T-PAPER", "SHORT", w + "25050CE", 65, 191.4, None, monday("10:30"), sl=287.1, tp=38.3)
    leg("TMA_V2", "PAPER", "T-PAPER", "LONG", w + "26100CE", 65, 12.6, None, monday("10:30"))
    # paper: closed today, one won and one lost; a dozen weeks of closed ones before
    leg("ORB_V1", "PAPER", "O-1", "LONG", w + "25300CE", 130, 96.0, 108.0, today("09:31"), today("10:48"), "TP", sl=25240, tp=108)
    leg("EMC_V1", "PAPER", "E-1", "LONG", w + "25400PE", 130, 110.0, 92.0, today("11:20"), today("12:10"), "SL", sl=92, tp=146)
    # live, in the paper table: open, closed today, closed on Monday
    leg("ORB_V1", "LIVE", "O-L", "LONG", w + "25350CE", 130, 88.0, None, today("09:31"), sl=25240, tp=118)
    leg("EMC_V1", "LIVE", "E-L", "LONG", w + "25550PE", 65, 120.0, 151.0, today("11:20"), today("12:30"), "TP", sl=96, tp=151)
    leg("BRK_V1", "LIVE", "B-L", "LONG", w + "25250CE", 65, 140.0, 118.0, monday("10:41"), monday("12:02"), "SL", sl=118, tp=184)
    # live, elsewhere: a condor open since 09:18, one closed at the open, a BANKNIFTY call, and Timberwolf since April
    condor("I-NOW", today("09:18"), (None,) * 4)
    condor("I-MON", monday("09:18"), (118.0, 104.0, 7.0, 8.0), today("09:16"))
    leg("BB_V2", "LIVE", "", "LONG", "BANKNIFTY26NOV58000CE", 60, 410.0, 455.0, at(date(2026, 11, 12), "10:15"), at(date(2026, 11, 12), "11:40"), "TP", sl=380, tp=455)
    d, n = date(2026, 4, 1), 0
    while d < TODAY:
        if d.weekday() < 5:
            n += 1
            if n % 3 == 0:                                             # June and September lose, the other months win
                move = (17 if d.month % 3 else -14) + (n * 53) % 41 - 20
                leg("TMA_V2", "LIVE", f"T{n}", "SHORT", w + "25100PE", 130, 190.0, 190.0 - move, at(d, "10:05"), at(d, "14:40"), "XOVER", sl=285, tp=38)
                leg("TMA_V2", "LIVE", f"T{n}", "LONG", w + "24000PE", 130, 9.0, 6.5, at(d, "10:05"), at(d, "14:40"), "XOVER", charges=31.0)
            if d >= date(2026, 9, 1):
                leg("ORB_V1", "PAPER", f"O{n}", "LONG", w + "25300CE", 130, 100.0, 100.0 + (n * 37) % 29 - 12, at(d, "10:00"), at(d, "10:45"), "EOD", sl=25200, tp=130)
                leg("EMC_V1", "PAPER", f"E{n}", "LONG", w + "25400PE", 65, 120.0, 120.0 + (n * 23) % 31 - 16, at(d, "11:20"), at(d, "13:10"), "SL", sl=96, tp=151)
        d += timedelta(days=1)
    c.commit()


seed()
PRICES = {"NIFTY26N24" + k: v for k, v in {"25700CE": 52.4, "24600PE": 66.2, "26800CE": 3.1, "23500PE": 4.6, "25050CE": 142.1, "26100CE": 11.3, "25350CE": 101.5,
                                           "25450CE": 78.35, "24800PE": 91.2, "26300CE": 6.05, "23900PE": 17.25}.items()}
U.start(PORT)
from playwright.sync_api import sync_playwright                        # noqa: E402

MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = os.environ.get("CHROME") or (MAC if os.path.exists(MAC) else "/usr/bin/google-chrome")
arg = lambda name: sys.argv[sys.argv.index(name) + 1] if name in sys.argv else None
SHOTS, ONLY = arg("--shots"), arg("--only")
SET = U.app_settings_api.SETTINGS_FILE
SET.parent.mkdir(parents=True, exist_ok=True)
THEMES = ("dark", "light", "terminal", "kolam", "arcade", "thalapathy")
fails, N = [], [0]


def check(tc, cond, msg, detail=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + ("" if cond else f"\n        -> {str(detail)[:900]}"), flush=True)
    if not cond:
        fails.append(tc)


def reply(body):
    return body if callable(body) else lambda route: route.fulfill(json=body)


def open_page(b, path, size=(1440, 900), level="admin", theme="dark", answers=None, zone="Asia/Kolkata", ready=True):
    SET.write_text(json.dumps({"dashboard_layout": "modern", "theme": theme}))
    license_state.ui_level = lambda: "admin" if level == "admin" else "standard"   # the routes answer for the licence the page is opened with
    phone = size[0] < 700
    ctx = b.new_context(viewport={"width": size[0], "height": size[1]}, timezone_id=zone, device_scale_factor=2 if phone else 1, has_touch=phone, is_mobile=phone)
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.clock.set_fixed_time("2026-11-17T13:05:00+05:30")
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}');")
    quiet = {"**/system/license": dict(U.LICENSE, ui_level=level, strategies=["*"], status="VALID", valid=True), "**/ltp_snapshot": PRICES, "**/market_indices": MARKET,
             "**/positions/today*": {"open": [], "closed": []},
             "**/api/trust/summary": {"sources": []}, "**/api/trust/marks": {"marks": [], "calendar": []},
             "**/api/gap-risk/now*": {"result": {}, "settings": {"limit": 100000, "moves": [1, 2], "telegram": True, "enabled": True}, "job_time": "15:35", "last": None}}
    for url, body in {**quiet, **(answers or {})}.items():
        pg.route(url, reply(body))
    pg.goto(f"http://preview.test:{PORT}/#{path}", wait_until="domcontentloaded")
    pg.wait_for_selector("[data-figure='Open now']", timeout=30000)
    if ready:
        settled(pg)
    return pg


def settled(pg):
    """the figures stand and nothing is being read any more"""
    pg.wait_for_function("(() => { const c = [...document.querySelectorAll('[data-figure]')].find(e => e.dataset.figure.startsWith('Closed')); return c && !c.innerText.includes('—') && !/Reading the/.test(document.querySelector('[data-page]').innerText); })()", timeout=20000)
    pg.wait_for_timeout(120)


def period(pg, value, dates=None):
    if pg.locator("[data-testid=period-open]").count():
        pg.locator("[data-testid=period-open]").click()
    pg.locator(f"[data-page] [data-value={value}]").click()
    if dates:
        pg.get_by_label("From", exact=True).fill(dates[0])
        pg.get_by_label("To", exact=True).fill(dates[1])
    settled(pg)


def tab(pg, name):
    pg.locator(f"[data-tab={name}]").click()
    pg.wait_for_timeout(250)


def figure(pg, label):
    """[the amount, the small line] of one of the four figures"""
    return pg.locator(f"[data-figure='{label}']").inner_text().split("\n")[1:]


def more(pg, label):
    """one line of "More figures" """
    if not pg.locator("[data-testid=more-figures]").count():
        pg.locator("[data-testid=more-open]").click()
    return pg.evaluate("l => [...document.querySelectorAll('[data-testid=more-figures] span')].find(e => e.textContent === l).nextElementSibling.innerText", label)


def rows(pg):
    return pg.evaluate("[...document.querySelectorAll('[data-trade]')].map(e => { const c = e.cloneNode(true); c.querySelectorAll('span, td, div').forEach(x => { x.prepend(' '); x.append(' '); }); return c.textContent.replace(/\\s+/g, ' ').trim(); })")   # a space between the name and the grey id


# what the page itself says, without the two panels of their own under the list (lot sizer, margin log) and their tests
MINE = """() => { const copy = document.querySelector('[data-page]').cloneNode(true), end = copy.querySelector('[data-testid=live-sizer]');
  if (end) { while (end.nextSibling) end.nextSibling.remove(); end.remove(); }
  copy.querySelectorAll('td, th, div, button, option, h1, h2, span').forEach(e => e.append(' '));
  return copy.textContent.replace(/\\s+/g, ' ') + ' ' + [...copy.querySelectorAll('[title], title')].map(e => e.getAttribute('title') || e.textContent).join(' '); }"""
SCREEN = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
WIDER = """() => { const W = document.documentElement.clientWidth, root = document.querySelector('[data-page]'), out = [];
  const slides = (e) => { for (let p = e.parentElement; p && p !== root; p = p.parentElement) if (/auto|scroll/.test(getComputedStyle(p).overflowX) && p.scrollWidth > p.clientWidth + 1) return true; return false; };
  for (const e of root.querySelectorAll('*')) { const r = e.getBoundingClientRect();
    if (r.width && r.height && (r.right > W + 1 || r.left < -1) && !slides(e)) out.push(`${e.tagName} ${(e.textContent || '').trim().slice(0, 40)} ends at ${Math.round(r.right)}`); }
  const t = root.querySelector('[data-sort]')?.closest('table').parentElement; if (t && t.scrollWidth > t.clientWidth + 1) out.push(`the list is ${t.scrollWidth - t.clientWidth} px wider than its card`);
  return out.slice(0, 5); }"""


def csv_file(pg):
    with pg.expect_download(timeout=10000) as got:
        pg.get_by_role("button", name="Download CSV").click()
    with open(got.value.path(), encoding="utf-8-sig") as f:
        return list(csv.DictReader(io.StringIO(f.read())))


def shot(pg, name, full=False):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=full)


def close(pg, where):
    check("TC-UITRD-0080", pg.errors == [], f"{where}: no script error", pg.errors)
    pg.context.close()


def like_statement(pg, book):
    """the page against the Statement, for the same days"""
    for value, words, month, day, dates in (("today", "today", "2026-11", "2026-11-17", None), ("yesterday", "yesterday", "2026-11", "2026-11-16", None),
                                            ("month", "this month", "2026-11", None, None), ("dates", "October by its dates", "2026-10", None, ("2026-10-01", "2026-10-31"))):
        st = S.get_statement(month=month, book=book)
        want = next(d for d in st["days"] if d["day"] == day) if day else st["summary"]
        period(pg, value, dates)
        got = (sum(map(int, re.findall(r"\d+", figure(pg, "Won and lost")[0]))), more(pg, "Before charges"))
        ok = got == (want["positions"], S._rs(want["gross"]))
        if book == "LIVE":                                             # the paper page works its charges out by itself
            got += (more(pg, "After charges"),)
            ok = got == (want["positions"], S._rs(want["gross"]), S._rs(want["net"]))
        check("TC-UITRD-0060", ok and want["positions"] > 0, f"{book}, {words}: {got[0]} trades and {got[1]} before charges, as on the Statement", (got, want))


# ── the parts ────────────────────────────────────────────────────────────────

def trades(b):
    pg = open_page(b, "/paper-trades")
    got = rows(pg)
    check("TC-UITRD-0059", [r.split()[0] for r in got] == ["Tigris", "Timberwolf", "Ember", "Outrider"] and got[0].startswith("Tigris TSG V1 Strangle with wings 10 09:16 open")
          and got[1].startswith("Timberwolf TMA V2 Call spread 1 Mon 16 Nov, 10:30 open"), "Trades: whole trades of the real route, the open ones first, then the closed ones, newest first", got)
    check("TC-UITRD-0059", figure(pg, "Open now") == ["+₹5,005", "before charges"] and figure(pg, "Trades") == ["4", "2 open, 2 closed"] and figure(pg, "Won and lost")[0] == "1 won, 1 lost",
          "the four figures count them", [figure(pg, x) for x in ("Open now", "Trades", "Won and lost")])
    text = pg.evaluate(MINE)
    check("TC-UITRD-0061", "25,350" not in text and "25,550" not in text and pg.locator("[data-page] [data-mode]").all_inner_texts() == ["PAPER"] and not re.search(r"\bLIVE\b", text),
          "no live trade on Trades, although Outrider, Ember and Breaker keep their live rows in the same table", text[:500])
    shot(pg, "trades-1440")

    PRICES["NIFTY26N2425050CE"] = 152.1                                # the next answer brings another price
    pg.wait_for_function("[...document.querySelectorAll('[data-trade]')][1].innerText.includes('+₹2,470')", timeout=8000)
    PRICES["NIFTY26N2425050CE"] = 142.1
    pg.locator("[data-trade]").nth(1).click()
    text = pg.evaluate(MINE)
    check("TC-UITRD-0062", all(x in text for x in ("Sold 25,050 CE 24 Nov", "Bought 26,100 CE 24 Nov", "stop 287.10,", "points away", "target 38.30,", "protection leg")),
          "a press on a trade shows its legs in words, with the distance to stop and target, and the price moved by itself", text[-900:])
    pg.locator("[data-trade]").nth(1).click()
    check("TC-UITRD-0062", pg.locator("[data-trade]").nth(1).get_attribute("aria-expanded") == "false" and "Bought 26,100 CE" not in pg.evaluate(MINE), "a second press folds it again")

    like_statement(pg, "PAPER")
    period(pg, "all")
    total = int(figure(pg, "Trades")[0])
    first = pg.locator("[data-trade]").count()
    pg.get_by_role("button", name="Show 50 more").click()
    second = pg.locator("[data-trade]").count()
    pg.get_by_role("button", name=re.compile(r"^Show \d+ more$")).click()
    check("TC-UITRD-0063", (first, second) == (50, 100) and pg.locator("[data-trade]").count() == total and 100 < total <= 150 and not pg.get_by_role("button", name=re.compile("^Show .* more$")).count(),
          f"fifty trades, then fifty more, then the rest: {total}", (first, second, pg.locator("[data-trade]").count(), total))
    check("TC-UITRD-0061", "25,350" not in pg.evaluate(MINE) and not re.search(r"\bLIVE\b", pg.evaluate(MINE)), "no live trade under All either")

    search = pg.locator("[data-page] input[type=search]")
    search.fill("ember 13 nov")
    pg.wait_for_function("document.querySelectorAll('[data-trade]').length === 1", timeout=5000)
    one = (rows(pg)[0], figure(pg, "Trades")[0])
    pg.locator("[data-page]").get_by_role("button", name="Clear", exact=True).click()
    pg.wait_for_function("document.querySelectorAll('[data-trade]').length === 50", timeout=5000)
    check("TC-UITRD-0064", one[0].startswith("Ember EMC V1 Bought put 1 Fri 13 Nov, 11:20 Fri 13 Nov, 13:10") and one[1] == "1" and search.input_value() == "", "the search finds one trade by name and day, the figures count only it, Clear brings all back", one)
    pg.locator("[data-testid=strat-open]").click()
    pg.locator("[data-strat=EMC_V1]").click()
    settled(pg)
    ember = (figure(pg, "Trades")[0], {r.split()[0] for r in rows(pg)})
    pg.locator("[data-testid=strat-open]").click()
    pg.locator("[data-strat-box=ORB_V1]").click()
    pg.mouse.click(700, 5)
    settled(pg)
    both = figure(pg, "Trades")[0]
    side = pg.locator("[data-testid=strat-breakdown]").inner_text() if pg.locator("[data-testid=strat-breakdown]").count() else ""
    check("TC-UITRD-0064", ember[1] == {"Ember"} and int(both) == total - 2 and "Ember" in side and "Outrider" in side and pg.locator("[data-testid=strat-equity] svg").count() == 1,
          "one strategy, then two side by side with their money as a line", (ember, both, total, side[:200]))
    shot(pg, "trades-two-strategies-1440", full=True)

    legs = csv_file(pg)
    mine = [r for r in P.get_paper_trades()["closed"] if r["strategy_name"] in ("ORB_V1", "EMC_V1") and r["trade_mode"] == "PAPER"]
    check("TC-UITRD-0065", len(legs) == len(mine) and round(sum(float(x["Gross P/L"]) for x in legs), 2) == round(sum(r["pnl_value"] for r in mine), 2) and not any("25350" in x["Symbol"] or "25550" in x["Symbol"] for x in legs)
          and {"SL", "TP", "Exit Reason"} <= set(legs[0]) and next(x for x in legs if x["Entry Time"].startswith("17/11/2026, 09:31"))["SL"] == "index 25240", "the file holds every leg on the page, adds up to its figures, and no live one", (len(legs), len(mine), legs[:1]))
    close(pg, "Trades, admin")

    pg = open_page(b, "/paper-trades", (1100, 720), "user")
    period(pg, "all")
    for i in range(4):
        if pg.locator("[data-trade]").nth(i).get_attribute("aria-expanded") == "false":
            pg.locator("[data-trade]").nth(i).click()
    more(pg, "Win rate")
    limited(pg, "Trades")
    legs = csv_file(pg)
    text = json.dumps(legs)
    check("TC-UITRD-0066", len(legs) > 100 and not {"SL", "TP"} & set(legs[0]) and not RULES.search(text.replace("NIFTY26", "")) and {x["Strategy"] for x in legs} == {"Tigris", "Timberwolf", "Ember", "Outrider"}
          and {x["Exit Reason"] for x in legs} <= {"", "Closed"}, "Trades: a standard user's file holds code names, no stop, no target, no reason of a rule", (sorted(legs[0]), text[:300]))
    fits(pg, "Trades", (1440, 1280, 1100), whole=True)
    tab(pg, "statement")
    pg.wait_for_selector("[data-testid=statement-capital]", timeout=15000)
    fits(pg, "Trades, Statement", (1440, 1100), whole=True)
    limited(pg, "Trades, Statement")
    close(pg, "Trades, standard user")


RULES = re.compile(r"\b[A-Z]{2,5}\d?[ _]V\d\b|\b(?:stop|target|trail\w*|end of day|signal|time limit|protection|wings?|replay|group|SL|TP|EOD|XOVER|NEXT_OPEN)\b|NIFTY26", re.I)


def limited(pg, where):
    text = pg.evaluate(MINE)
    check("TC-UITRD-0066", not RULES.search(text), f"{where}: a standard user reads no rule, no stop, no id", [text[max(0, m.start() - 40):m.end() + 40] for m in list(RULES.finditer(text))[:4]])


def fits(pg, where, widths, whole):
    out = {}
    for w in widths:
        pg.set_viewport_size({"width": w, "height": pg.viewport_size["height"]})
        pg.wait_for_timeout(250)
        over = pg.evaluate(SCREEN) if whole else 0
        out[w] = ([f"the page is {over} px wider than the window"] if over > 0 else []) + pg.evaluate(WIDER)
    check("TC-UITRD-0067", not any(out.values()), f"{where}: nothing is wider than the window at {', '.join(map(str, widths))} px", out)


def analytics(b):
    pg = open_page(b, "/analytics", zone="America/New_York")           # a computer in another zone: the days and times stay India's
    got = rows(pg)
    check("TC-UITRD-0068", [r.split()[0] for r in got] == ["Outrider", "Icarus", "Ember", "Icarus"] and "open +₹1,755" in got[0] and got[1].startswith("Icarus IC V2 Iron condor 3 09:18 open")
          and "12:30 Target reached ≈₹70 +₹1,945" in got[2] and "Mon 16 Nov, 09:18 09:16" in got[3], "Analytics: the live trades, open first, also those Outrider and Ember keep in the paper table, with their charges", got)
    check("TC-UITRD-0068", pg.locator("[data-page] [data-mode]").all_inner_texts() == ["LIVE"] and not re.search(r"25,700|25,300|\bPAPER\b", pg.evaluate(MINE)), "and no paper trade", pg.evaluate(MINE)[:400])
    shot(pg, "analytics-1440")
    like_statement(pg, "LIVE")
    period(pg, "yesterday")
    check("TC-UITRD-0068", any(r.startswith("Breaker") and "−₹1,496" in r for r in rows(pg)), "Breaker's live trade of Monday stands under Yesterday", rows(pg))
    period(pg, "all")
    legs = csv_file(pg)
    closed = [r for r in H.get_trade_history(from_ts=None, to_ts=None, strategy_id=None, day_by="exit", open_now=True) if r["state"] == "CLOSED"]
    check("TC-UITRD-0065", len(legs) == len(closed) and round(sum(float(x["PnL"]) for x in legs), 2) == round(sum(r["pnl_value"] for r in closed), 2) and {"ORB_V1", "EMC_V1", "BRK_V1", "BB_V2"} - {x["Strategy"] for x in legs} == {"ORB_V1"}
          and legs[0]["Entry Time"].endswith("at 10:05"), "Analytics: the file holds every closed live leg, with the ones out of the paper table, and adds up; its times are India's", (len(legs), len(closed), legs[:1]))

    tab(pg, "overview")
    for w in (1440, 1100, 1700):                                       # the tab was closed when the page opened, then the window changes
        pg.set_viewport_size({"width": w, "height": 900})
        pg.wait_for_timeout(300)
        got = pg.evaluate("(() => { const s = document.querySelector('[data-testid=equity]'), c = s.querySelector('svg').getBoundingClientRect(), b = s.getBoundingClientRect(), p = parseFloat(getComputedStyle(s).paddingLeft); return [Math.round(b.width - 2 * p - 2), Math.round(c.width)]; })()")
        check("TC-UITRD-0069", abs(got[0] - got[1]) <= 2 and got[1] > 900, f"{w} px: the equity curve is as wide as its card ({got[1]} px)", got)
    pg.set_viewport_size({"width": 1440, "height": 900})
    shot(pg, "analytics-equity-1440", full=True)
    tab(pg, "breakdown")
    names = pg.evaluate("[...document.querySelectorAll('[data-row]')].map(e => e.dataset.row)")
    check("TC-UITRD-0070", names == ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "NIFTY", "BANKNIFTY", "Calls", "Puts"], "weekdays in their own order, then the instruments, then calls and puts", names)
    shot(pg, "analytics-breakdown-1440", full=True)
    tab(pg, "monthly")
    tiles = pg.evaluate("[...document.querySelectorAll('[data-month]')].map(e => [e.dataset.month, e.innerText, e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight])")
    want = {m: S.get_statement(month=m, book="LIVE")["summary"] for m in [f"2026-{k:02}" for k in range(4, 12)]}
    check("TC-UITRD-0071", [t[0] for t in tiles] == list(want) and all(t[2] and S._rs(want[t[0]]["gross"]) in t[1] and S._rs(want[t[0]]["net"]) in t[1] and f"{want[t[0]]['positions']} trade" in t[1] for t in tiles)
          and any("−₹" in t[1].split("\n")[1] for t in tiles) and any("+₹" in t[1].split("\n")[1] for t in tiles), "one tile a month in their order, with the money and the trades of the Statement, all text inside its tile", tiles)
    shot(pg, "analytics-monthly-1440", full=True)
    for name in ("slippage", "trust", "gaprisk"):
        tab(pg, name)
        check("TC-UITRD-0072", pg.locator(f"[data-tab={name}]").get_attribute("aria-pressed") == "true" and not pg.locator("[data-page] input[type=search]").count(), f"an admin opens {name}; its own dates, so the search above steps aside")
    close(pg, "Analytics, admin")

    pg = open_page(b, "/analytics", (1100, 720), "user")
    check("TC-UITRD-0072", pg.evaluate("[...document.querySelectorAll('[data-tab]')].map(e => e.dataset.tab)") == ["trades", "overview", "breakdown", "monthly", "statement"], "a standard user has no slippage, trust or gap risk tab")
    period(pg, "all")
    for i in range(4):
        if pg.locator("[data-trade]").nth(i).get_attribute("aria-expanded") == "false":
            pg.locator("[data-trade]").nth(i).click()
    legs = csv_file(pg)
    text = json.dumps([{k: v for k, v in x.items() if k != "Symbol"} for x in legs])
    check("TC-UITRD-0066", len(legs) > 90 and not {"Group", "Leg"} & set(legs[0]) and not RULES.search(text) and {"Icarus", "Timberwolf", "Ember", "Breaker", "Baobab"} == {x["Strategy"] for x in legs},
          "Analytics: a standard user's file holds code names, no ids, no reason of a rule", (sorted(legs[0]), {x["Strategy"] for x in legs}, RULES.findall(text)[:3]))
    for name in ("trades", "overview", "breakdown", "monthly", "statement"):
        tab(pg, name)
        if name == "statement":
            pg.wait_for_selector("[data-testid=statement-capital]", timeout=15000)
        fits(pg, f"Analytics, {name}", (1440, 1280, 1100), whole=True)
        limited(pg, f"Analytics, {name}")
    close(pg, "Analytics, standard user")


SMALL = """() => { const end = document.querySelector('[data-testid=live-sizer]'), before = (e) => !end || !(end.compareDocumentPosition(e) & (Node.DOCUMENT_POSITION_FOLLOWING | Node.DOCUMENT_POSITION_CONTAINED_BY));
  return [...document.querySelectorAll('[data-page] button, [data-page] select, [data-page] input:not([type=checkbox]), [data-page] label:has(input[type=checkbox]), [data-page] [data-trade]')]
  .filter(e => e.getClientRects().length && before(e) && e.getBoundingClientRect().height < 43.5).map(e => `${(e.innerText || e.getAttribute('aria-label') || e.placeholder || e.tagName).trim().slice(0, 30)}: ${Math.round(e.getBoundingClientRect().height)} px`); }"""
TINY = """() => { const out = new Set(), end = document.querySelector('[data-testid=live-sizer]'), w = document.createTreeWalker(document.querySelector('[data-page]'), NodeFilter.SHOW_TEXT);
  while (w.nextNode()) { const e = w.currentNode.parentElement; if (end && (end.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING || end.contains(e))) break;
    if (w.currentNode.data.trim() && e.getClientRects().length && parseFloat(getComputedStyle(e).fontSize) < 11) out.add(`${w.currentNode.data.trim().slice(0, 30)}: ${getComputedStyle(e).fontSize}`); } return [...out].slice(0, 5); }"""


SPLIT = """() => { const out = [], w = document.createTreeWalker(document.querySelector('[data-page]'), NodeFilter.SHOW_TEXT);
  while (w.nextNode()) for (const m of w.currentNode.data.matchAll(/[+−≈]+₹[\\d,]+/g)) { const r = document.createRange(); r.setStart(w.currentNode, m.index); r.setEnd(w.currentNode, m.index + m[0].length);
    if (new Set([...r.getClientRects()].filter(x => x.width > 1).map(x => Math.round(x.top))).size > 1) out.push(m[0]); } return out.slice(0, 6); }"""


def phone(b):
    for path, title, level, tabs in (("/paper-trades", "Trades", "admin", ("trades", "statement")), ("/analytics", "Analytics", "user", ("trades", "overview", "breakdown", "monthly", "statement"))):
        pg = open_page(b, path, (390, 844), level)
        check("TC-UITRD-0073", pg.locator("[data-page] table [data-trade], [data-sort]").count() == 0 and pg.locator("[data-trade]").count() == 4 and pg.locator("[data-trade]").first.get_attribute("aria-expanded") == "true",
              f"{title}: a card for each trade instead of a table, the newest open one unfolded")
        pg.locator("[data-trade]").nth(1).tap()
        check("TC-UITRD-0073", pg.locator("[data-trade]").nth(1).get_attribute("aria-expanded") == "true", f"{title}: a tap on a card shows its legs")
        shot(pg, f"phone-{title.lower()}", full=True)
        pg.locator("[data-testid=period-open]").tap()
        pg.wait_for_timeout(150)
        boxes = {"dates": pg.evaluate("[...document.querySelectorAll('[data-page] [data-value]')].map(e => { const r = e.getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom, r.height]; })")}
        pg.locator("[data-page] [data-value=all]").tap()
        settled(pg)
        pg.locator("[data-testid=strat-open]").tap()
        pg.wait_for_timeout(150)
        boxes["strategies"] = pg.evaluate("[...document.querySelectorAll('[data-testid=strat-tabs] button')].map(e => { e.scrollIntoView({ block: 'nearest' }); const r = e.getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom, r.height]; })")
        shot(pg, f"phone-{title.lower()}-strategies")
        check("TC-UITRD-0074", len(boxes["dates"]) == 6 and len(boxes["strategies"]) >= 5 and all(x[0] >= 0 and x[1] <= 390 and x[2] >= 0 and x[3] <= 844 and x[4] >= 43.5 for v in boxes.values() for x in v),
              f"{title}: the lists of dates and strategies open inside the screen, every line can be reached and is 44 px high", boxes)
        pg.locator("[data-strat=TMA_V2]").tap()
        settled(pg)
        check("TC-UITRD-0074", {r.split()[0] for r in rows(pg)} == {"Timberwolf"} and "Timberwolf" in pg.locator("[data-testid=strat-open]").inner_text(), f"{title}: a tap on a strategy shows only its trades")
        pg.locator("[data-testid=strat-open]").tap()
        pg.locator("[data-strat=ALL]").tap()
        pg.get_by_role("button", name="Find", exact=True).tap()
        more(pg, "Win rate")
        for name in tabs:
            tab(pg, name)
            if name == "statement":
                pg.wait_for_selector("[data-testid=statement-capital]", timeout=15000)
            fits(pg, f"{title}, {name}", (390, 375, 360), whole=True)
            pg.set_viewport_size({"width": 390, "height": 844})
            split = pg.evaluate(SPLIT)
            check("TC-UITRD-0083", split == [], f"{title}, {name}: no amount is broken between its sign and its digits", split)
            small, tiny = pg.evaluate(SMALL), pg.evaluate(TINY)
            check("TC-UITRD-0075", small == [], f"{title}, {name}: everything to tap is at least 44 px high", small)
            check("TC-UITRD-0076", tiny == [], f"{title}, {name}: no text under 11 px", tiny)
            pg.set_viewport_size({"width": 390, "height": 844})
            shot(pg, f"phone-{title.lower()}-{name}", full=True)
        close(pg, f"{title} on a phone")


# text against what lies under it, painted by the browser itself: it knows every way a theme writes a colour
CONTRAST = """() => { const g = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
  const paint = (cs) => { g.clearRect(0, 0, 1, 1); for (const c of cs) { g.fillStyle = c; g.fillRect(0, 0, 1, 1); } return [...g.getImageData(0, 0, 1, 1).data].slice(0, 3); };
  const lum = (c) => { const [r, h, b] = c.map(v => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * h + 0.0722 * b; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return Math.round((x + 0.05) / (y + 0.05) * 100) / 100; };
  const root = document.querySelector('[data-page]'), end = document.querySelector('[data-testid=live-sizer]'), page = getComputedStyle(document.documentElement).getPropertyValue('--c-bg-primary').trim(), out = [];
  const under = (e) => { const cs = []; for (let p = e; p; p = p.parentElement) cs.unshift(getComputedStyle(p).backgroundColor); return [page, ...cs]; };
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) { const e = w.currentNode.parentElement, s = getComputedStyle(e), text = w.currentNode.data.trim();
    if (!text || !e.getClientRects().length || e.closest('title, [data-mode], button:disabled') || s.backgroundClip === 'text' || end && (end.contains(e) || end.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
    const u = under(e); out.push([ratio(paint(u), paint([...u, e.ownerSVGElement ? s.fill : s.color])), text.slice(0, 40), /₹/.test(text), !!e.closest('[data-month]')]); }
  for (const e of root.querySelectorAll('[data-testid=equity] path[stroke]:not([stroke=none])')) { const u = under(e.ownerSVGElement); out.push([ratio(paint(u), paint([...u, getComputedStyle(e).stroke])), 'the line', true, false]); }
  return out; }"""


def themes(b):
    for theme in THEMES:
        seen = {}
        pg = open_page(b, "/analytics", theme=theme)
        period(pg, "all")
        more(pg, "Win rate")
        for name in ("trades", "overview", "breakdown", "monthly"):
            tab(pg, name)
            seen[name] = pg.evaluate(CONTRAST)
            shot(pg, f"theme-{theme}-{name}")
        close(pg, f"{theme}, Analytics")
        money, words = [x for v in seen.values() for x in v if x[2]], [x for v in seen.values() for x in v if not x[2]]
        tiles = [x for x in seen["monthly"] if x[3]]
        # green, red and the grey of ₹0 are the theme's own and stand on a plain card as it gives them (light: 3.8 to 1); so is the blue of a link (kolam: 4.3)
        plain = [x for x in money if re.fullmatch(r"[+−]?₹[\d,]+|the line", x[1])]
        said = [x for x in money + words if x not in plain]
        check("TC-UITRD-0077", len(tiles) >= 24 and min(tiles)[0] >= 3.7, f"{theme}: the money on the monthly tiles can be read, the weakest {min(tiles)[0]} to 1", sorted(tiles)[:6])
        check("TC-UITRD-0077", min(plain)[0] >= 3.5 and min(said)[0] >= 4.2, f"{theme}: so can the list, the curve and the breakdown: amounts {min(plain)[0]} to 1, words {min(said)[0]}", (sorted(plain)[:5], sorted(said)[:8]))


def answers(b):
    down = lambda r: r.fulfill(status=500, body="Internal Server Error")
    ask_again = "window.dispatchEvent(new Event('scalp:trade'))"       # what the app itself sends after a trade
    # nothing traded yet
    for path, answer, word, tabs in (("/paper-trades", {"**/paper_trades": {"open": [], "closed": []}}, "paper", ()), ("/analytics", {"**/trades/history*": []}, "live", ("overview", "breakdown", "monthly"))):
        pg = open_page(b, path, answers=answer)
        text = pg.evaluate(MINE)
        check("TC-UITRD-0078", figure(pg, "Open now") == ["₹0", "nothing open"] and "No trades today" in text and f"A {word} trade appears here as soon as a strategy opens one." in text, f"an empty app, {path}: it says what will appear here", text[:500])
        for name in tabs:
            tab(pg, name)
            check("TC-UITRD-0078", "No closed trades today" in pg.evaluate(MINE) and not pg.locator(f"[data-testid=equity], [data-testid={name}]").count(), f"an empty app, {name}: a sentence, no empty chart")
        close(pg, f"empty app, {path}")
    # not one answer, then a good one; then a gap, and good again
    for path, url in (("/paper-trades", "**/paper_trades"), ("/analytics", "**/trades/history*")):
        pg = open_page(b, path, answers={url: down}, ready=False)
        pg.wait_for_function("document.querySelector('[data-page]').innerText.includes('could not be loaded')", timeout=15000)
        check("TC-UITRD-0079", figure(pg, "Open now")[0] == "—" and "₹0" not in pg.evaluate(MINE), f"{path}, the first read fails: it says so, and shows no ₹0 for what it does not know", pg.evaluate(MINE)[:400])
        pg.unroute(url)
        pg.evaluate(ask_again)
        settled(pg)
        good = (rows(pg), figure(pg, "Open now"))
        pg.route(url, down)
        pg.evaluate(ask_again)
        pg.wait_for_function("document.querySelector('[data-page]').innerText.includes('Not updating since 13:05.')", timeout=15000)
        check("TC-UITRD-0079", good == (rows(pg), figure(pg, "Open now")) and len(good[0]) == 4, f"{path}, a later read fails: the trades and figures stay, with the time of the last answer", (good, rows(pg)))
        shot(pg, "outage" + path.replace("/", "-"))
        pg.unroute(url)
        pg.evaluate(ask_again)
        pg.wait_for_function("!document.querySelector('[data-page]').innerText.includes('Not updating')", timeout=15000)
        if path == "/analytics":                                       # five missed answers for the prices, two seconds apart
            before = figure(pg, "Open now")[0]
            pg.route("**/ltp_snapshot", down)
            pg.wait_for_function("document.querySelector('[data-figure=\"Open now\"]').innerText.includes('before charges, prices from 13:05')", timeout=20000)
            check("TC-UITRD-0079", figure(pg, "Open now")[0] == before, "prices that stop coming: the last ones stay, with their time", (before, figure(pg, "Open now")))
        close(pg, f"{path}, reads that fail")
    # an app of an earlier version answers: no group for Timberwolf and Velvet, no word on which legs count, no open trade of an earlier day
    since = lambda r, days: at(TODAY - timedelta(days=days), "00:00") <= r["entry_time"]
    paper = P.get_paper_trades()
    old_paper = {k: [{a: v for a, v in r.items() if a != "group_id" or r["strategy_name"] not in ("TMA_V2", "VET_V1")} for r in paper[k]] for k in ("open", "closed")}
    old_live = [{a: v for a, v in r.items() if a in ("trade_id", "strategy_id", "tradingsymbol", "symbol", "side", "trade_direction", "entry_price", "exit_price", "qty", "pnl_value", "entry_time", "exit_time", "state", "exit_reason", "group_id")}
                for r in H.get_trade_history(from_ts=at(TODAY, "00:00"), to_ts=None, strategy_id=None, day_by="entry", open_now=False) if since(r, 0)]
    for path, answer, names in (("/paper-trades", {"**/paper_trades": old_paper}, ["Tigris", "Timberwolf", "Ember", "Outrider"]), ("/analytics", {"**/trades/history*": old_live}, ["Outrider", "Icarus", "Ember"])):
        pg = open_page(b, path, answers=answer)
        text = pg.evaluate(MINE)
        check("TC-UITRD-0081", [r.split()[0] for r in rows(pg)] == names and not re.search(r"NaN|undefined|null|Invalid", text), f"{path} with the answer of an earlier version: the same whole trades, no broken figure", (rows(pg), text[:300]))
        close(pg, f"{path}, an earlier version's answer")


def many(b):
    names = ("ORB_V1", "EMC_V1", "BRK_V1", "BB_V1")
    legs = [{"paper_trade_id": f"M{i}", "strategy_name": names[i % 4], "trade_mode": "PAPER", "symbol": f"NIFTY26N24{24000 + 50 * (i % 40)}{'CE' if i % 2 else 'PE'}", "side": "CE" if i % 2 else "PE", "trade_direction": "LONG",
             "entry_time": at(TODAY, "09:31") - 5400 * i, "exit_time": at(TODAY, "10:01") - 5400 * i, "entry_price": 100.0, "exit_price": 100.0 + (i * 7) % 23 - 10, "sl_price": 0, "tp_price": 0, "lots": 1, "lot_size": 65,
             "qty": 65, "exit_reason": "EOD", "pnl_value": 65.0 * ((i * 7) % 23 - 10), "state": "CLOSED", "group_id": None} for i in range(10000)]
    body = json.dumps({"open": [], "closed": legs})
    pg = open_page(b, "/paper-trades", answers={"**/paper_trades": lambda r: r.fulfill(body=body, content_type="application/json")})

    def took(do, done):
        t = time.perf_counter()
        do()
        pg.wait_for_function(done, timeout=20000)
        return time.perf_counter() - t
    figure_is = lambda n: f"document.querySelector('[data-figure=Trades]').innerText.includes('{n}')"
    drawn = "document.querySelectorAll('[data-trade]').length"
    times = {"All": took(lambda: pg.locator("[data-value=all]").click(), f"{figure_is('10000')} && {drawn} === 50"),
             "50 more": took(lambda: pg.get_by_role("button", name="Show 50 more").click(), f"{drawn} === 100"),
             "a search": took(lambda: pg.locator("[data-page] input[type=search]").fill("ember 24250"), f"{figure_is('250')} && {drawn} === 50"),
             "a strategy": took(lambda: (pg.locator("[data-page] input[type=search]").fill(""), pg.locator("[data-testid=strat-open]").click(), pg.locator("[data-strat=BRK_V1]").click()), figure_is("2500")),
             "sorted": took(lambda: pg.locator("[data-sort=pnl]").click(), "document.querySelector('[data-trade]').innerText.includes('+₹7')")}
    check("TC-UITRD-0082", max(times.values()) < 3, "ten thousand trades: every press answers quickly, never more than fifty new rows are drawn: " + ", ".join(f"{k} {v:.1f} s" for k, v in times.items()), times)
    close(pg, "ten thousand trades")


PARTS = (("trades", "Trades on a computer", trades), ("analytics", "Analytics on a computer", analytics), ("phone", "On a phone", phone), ("themes", "In six themes", themes),
         ("answers", "Empty, failing and old answers", answers), ("many", "Ten thousand trades", many))
if ONLY and set(ONLY.split(",")) - {p[0] for p in PARTS}:
    sys.exit(f"--only knows {', '.join(p[0] for p in PARTS)}")
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
    for key, title, run in PARTS:
        if ONLY and key not in ONLY.split(","):
            continue
        t0 = time.time()
        print(title)
        try:
            run(browser)
        except Exception as e:                                         # a wait that never ended fails its part, the others still run
            check(f"part-{key}", False, "the part could not finish", repr(e)[:700])
        print(f"  ({time.time() - t0:.0f} s)")
    browser.close()

print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
sys.exit(1 if fails else 0)
