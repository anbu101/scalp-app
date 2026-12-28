"""
test_ui_check.py — UI_CHECK_20261228 (TD-393): what was wrong on the pages of a server used from a phone, in a real browser.
The bottom line names the computer and says LIVE at every width, the phone's two lines hide nothing, an open page says that Scalp was
updated, and Today comes back from Week and Month. Runs beside an open Scalp (a port of its own, see ui_page.py).

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_check.py [--shots FOLDER] [--only bar,phone,update,period,pages]   [CHROME=/path/to/chrome]
"""
import copy
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_ui_fit import BIG, FITS, bad, desk, measure   # noqa: E402
from ui_page import FLEET, OVER, PHONE, Page, check, run, U   # noqa: E402

NAME = "Demo trading server"
WEEK = {"week_trades": 51, "week_from": "2026-11-11", "month_trades": 1, "month_from": "2026-11-01"}   # each book keeps its own two figures
BAR = """() => { const q = (s) => document.querySelector(s), n = q('[data-testid=computer-name]'), bar = q('[data-testid=status-bar]');
  return { name: n ? Math.round(n.getBoundingClientRect().width) : 0, cut: n ? n.scrollWidth > n.clientWidth + 1 : null, whose: (q('[data-testid=bar-whose]') || {}).innerText || '',
    version: !!q('[data-testid=bar-version]'), text: bar.innerText.replace(/\\s+/g, ' ') } }"""


def named(fn):
    """fn with the licence of a computer that has a name; the other suites keep theirs without one."""
    def part(b):
        U.LICENSE["label"] = NAME
        try:
            fn(b)
        finally:
            U.LICENSE.pop("label", None)
    part.__name__ = fn.__name__
    return part


def fleet(**live):
    f = copy.deepcopy(FLEET)
    f["totals"]["LIVE"].update(live)
    for t in f["totals"].values():
        t.update(WEEK)
    return f


@named
def bar(b):
    p = desk(b)
    fits, seen = {}, {}
    for w in (1920, 1680, 1440, 1366, 1280, 1180, 1100, 1000, 900, 820, 768):
        fits.update(measure(p, [w]))
        seen[w] = p.pg.evaluate(BAR)
        if w in (1440, 1100, 768):
            p.shot(f"bar-{w}")
    check("TC-UICHK-0030", not bad(fits), "with a computer's name and the longest figures the bottom line still fits on one line, from 1920 down to 768 px", bad(fits))
    check("TC-UICHK-0031", all("LIVE" in s["whose"] and s["name"] >= 70 and "CLOSED" in s["text"].upper() and "TODAY" in s["text"].upper() for s in seen.values()),
          "at every width: LIVE, the computer's name, Closed and Today", seen)
    check("TC-UICHK-0031", any(s["cut"] for s in seen.values()) and all(not s["version"] and not re.search(r"CLOSES IN|\d\d:\d\d:\d\d|Zerodha", s["text"], re.I) for s in seen.values() if s["cut"]),
          "the name is cut only after the version, the countdown and the rest have left", seen)
    check("TC-UICHK-0032", p.pg.title() == f"{NAME} · Scalp Terminal", "the browser's tab carries the name", p.pg.title())
    check("TC-UICHK-0030", p.close() is True, "no page error")
    p = desk(b, angel=True)
    two = measure(p, (1440, 1100, 768))
    check("TC-UICHK-0030", not bad(two) and all(NAME[:4] in g["text"] and "LIVE" in g["text"] for g in two.values()) and "v12.0.121" in two[1440]["text"],
          "with two brokers beside the name too; the version stands there at 1440", two)
    check("TC-UICHK-0030", p.close() is True, "no page error")


@named
def phone(b):
    for level in ("admin", "user"):
        p = Page(b, PHONE, level=level, positions=BIG, fleet=fleet())
        got = p.pg.evaluate("""() => { const r = (s) => document.querySelector(s).getBoundingClientRect(), a = r('[data-testid=phone-whose]'), f = r('[data-testid=phone-pnl]');
          window.scrollTo(0, 1e6); const strip = document.querySelector('[data-testid=phone-whose]').parentElement.getBoundingClientRect();
          const last = [...document.querySelectorAll('main *, #root *')].filter((e) => { const c = getComputedStyle(e); let q = e, fixed = false; while (q) { if (getComputedStyle(q).position === 'fixed') { fixed = true; break; } q = q.parentElement; }
            return !fixed && e.children.length === 0 && e.textContent.trim() && c.visibility !== 'hidden' && e.getClientRects().length; }).reduce((m, e) => Math.max(m, e.getBoundingClientRect().bottom), 0);
          return { a: [a.top, a.bottom, a.left, a.right], f: [f.top, f.bottom, f.left, f.right], strip: strip.top, last, w: innerWidth }; }""")
        check("TC-UICHK-0033", p.text("[data-testid=phone-whose]").startswith("LIVE at Zerodha") and NAME in p.text("[data-testid=phone-whose]"), f"phone, {level}: LIVE, the broker and the computer", p.text("[data-testid=phone-whose]"))
        check("TC-UICHK-0033", got["a"][1] <= got["f"][0] + 1 and max(got["a"][3], got["f"][3]) <= got["w"] and min(got["a"][2], got["f"][2]) >= 0, f"phone, {level}: two lines, neither over the edge nor on each other", got)
        check("TC-UICHK-0034", got["last"] <= got["strip"], f"phone, {level}: scrolled to its end, the page has nothing left behind the two lines", got)
        p.shot(f"phone-end-{level}")
        p.pg.evaluate("window.scrollTo(0, 0)")
        p.shot(f"phone-{level}")
        check("TC-UICHK-0033", p.close() is True, f"phone, {level}: no page error, not wider than the phone")


@named
def update(b):
    for size, name in ((PHONE, "phone"), ((1440, 900), "wide")):
        v = {"current_version": "12.0.134"}
        p = Page(b, size, answers={"**/system/version": lambda: v})
        before = "updated to" in p.body()
        v["current_version"] = "12.0.135"
        p.tick(5 * 60 * 1000 + 1000, 900)
        check("TC-UICHK-0035", not before and "updated to v12.0.135" in p.body(), f"{name}: an open page says within five minutes that Scalp was updated", p.body()[:300])
        p.shot(f"update-{name}")
        with p.pg.expect_navigation(timeout=15000):
            p.pg.get_by_role("button", name="Reload the page").first.click()
        p.pg.wait_for_selector("nav a", timeout=60000)
        p.tick(2000, 900)
        check("TC-UICHK-0035", "updated to" not in p.body(), f"{name}: the button loads the page again and the notice is gone", p.body()[:300])
        check("TC-UICHK-0035", p.close() is True, f"{name}: no page error")


TAPS = """() => { const r = (e) => { const q = e.getBoundingClientRect(); return [q.left, q.top, q.right, q.bottom]; }, hit = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
  const links = [...document.querySelectorAll('[data-testid=calm-hero] [data-period]')], rows = new Set(links.map((e) => Math.round(r(e)[1])));
  const others = [...document.querySelectorAll('[data-testid=calm-hero] button, [data-testid=stop-trading]')].filter((e) => !links.includes(e));
  const reach = (e) => { const q = r(e), x = (q[0] + q[2]) / 2; return [q[1] + 1, (q[1] + q[3]) / 2, q[3] - 1].every((y) => e.contains(document.elementFromPoint(x, y))); };
  return { rows: rows.size, height: Math.min(...links.map((e) => r(e)[3] - r(e)[1])), covers: links.flatMap((a, i) => [...others, ...links.slice(i + 1)].filter((o) => hit(r(a), r(o))).map((o) => o.innerText)),
    stop: reach(document.querySelector('[data-testid=stop-trading]')) }; }"""


@named
def period(b):
    alone = fleet()
    alone["totals"]["PAPER"]["rows"] = 0
    for size, name, f in ((PHONE, "phone", fleet()), ((360, 740), "360 px, lakhs", fleet(week_net=141250.0, month_net=290000.0)), ((375, 667), "small phone", fleet()), ((375, 667), "small phone, live trades only", alone), ((1440, 900), "wide", fleet())):
        p = Page(b, size, fleet=f)
        phone_ = size[0] < 700
        link = lambda k: p.pg.locator(f"[data-testid=calm-hero] [data-period={k}]")
        hero = lambda: p.text("[data-testid=calm-hero]")
        was, before = hero(), p.pg.evaluate(TAPS)
        link("week").first.click()
        p.pg.wait_for_timeout(400)
        got = p.pg.evaluate(TAPS)
        check("TC-UICHK-0036", "since Wed 11 Nov, after charges" in hero() and link("today").count() == 1, f"{name}: Week says since when, and a Today link stands there", hero())
        check("TC-UICHK-0036", got["rows"] == 1, f"{name}: Today, Week and Month stand on one line", got)
        check("TC-UICHK-0038", all(m["covers"] == [] and m["stop"] and (not phone_ or m["height"] >= 32) for m in (before, got)), f"{name}: each link has room for a finger and lies over no other button, Stop above all", (before, got))
        if phone_ and f is not alone:
            fig = "+₹1,41,250" if "lakhs" in name else "+₹41,250"
            tiles = [re.sub(r"\s+", " ", t.inner_text()) for t in p.pg.locator("[data-testid=calm-hero] [role=group][aria-label=Book] button").all()]
            check("TC-UICHK-0039", tiles == [f"Live {fig}", "Paper +₹12,840"], f"{name}: the Live and Paper buttons show the week too", tiles)
        p.shot(f"week-{name.replace(' ', '-').replace(',', '')}")
        link("today").first.click()
        p.pg.wait_for_timeout(400)
        check("TC-UICHK-0036", hero() == was, f"{name}: a tap on Today brings the day back as it was", (was, hero()))
        check("TC-UICHK-0036", p.close() is True, f"{name}: no page error")


@named
def pages(b):
    """Every page once, as admin and as a standard user, on three widths: no page error, nothing over the edge."""
    for level in ("admin", "user"):
        for size in ((1440, 900), (1100, 800), PHONE):
            for path in ("/", "/paper-trades", "/analytics", "/settings", "/connections"):
                p = Page(b, size, path=path, level=level, positions=BIG, fleet=fleet())
                over = p.pg.evaluate(OVER)
                p.shot(f"page-{level}-{size[0]}-{path.strip('/') or 'dashboard'}")
                body = p.body()
                ids = [i for i in ("IC V2", "TMA V2", "VET V1", "IC_V2", "TMA_V2", "Iron Condor") if i in body] if level == "user" else []
                ok = p.close()
                check("TC-UICHK-0037", ok is True and not over and not ids, f"{level}, {size[0]} px, {path}", (ok, over, ids))


if __name__ == "__main__":
    run(bar, phone, update, period, pages)
