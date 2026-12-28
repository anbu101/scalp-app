"""
test_ui_panel.py — UI_ONE_LOOK_20261225 (TD-360, findings 10, 16, 29 to 32 and 34): the one strategy panel on the real page, in a real browser:
widths, themes, what a standard licence can read, and every way to close a trade with what is sent. Made-up answers (frontend/scripts/panel_answers.mjs);
the app that may be running on this computer is never reached (ui_page.py).
    PYTHONPATH=../backend python3 uitest/test_ui_panel.py [--shots FOLDER] [--only part,part]
"""
import copy
import json
import os
import re
import subprocess

from ui_page import FLEET, OVER, PHONE, WIDE, Page, check, run

FRONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
JS = """
import * as A from "./scripts/panel_answers.mjs";
const { ALL, CONDOR, REPAIR, STRANGLE, clone, icState, std, tsg2, tsgLeg } = A;
const open = { ...clone(ALL), TMA_V1: clone(ALL.TMA_V2), BB_V3: clone(A.BB3), SNX_V1: clone(A.SNX) };   // ── BB3_PAPER_20261226 ── ── SNX_V1_20261228 ──
open.IC_V2 = icState([...CONDOR, { ...REPAIR, state: "OPEN", exit_price: null, exit_reason: null, ltp: 118.4, open_pnl: 4192, pnl: null, ltp_age_s: 3 }]);
open.TSG_V2 = tsg2([...STRANGLE, tsgLeg("L2ADJ1", "BUY", "PE", 24650, 140, 151.5, 0.15, { iv_threshold: null }), tsgLeg("NOON", "BUY", "CE", 25500, 110, 121, 0.14, { iv_threshold: null })]);
// ── SNX_WEEKEND_20261229 ── Sphinx's weekend option held over the break, and a day on which the yesterday rule leaves out the puts
const wk = { ...clone(A.SNX), phase: "HOLDING_OVERNIGHT", position: { ...A.SNX.position, symbol: "SENSEX26N1984900PE", side: "PE", leg: "weekend", sl: null, tp: null, entry: 470, mark: 517, carried: true }, yesterday: { move: 1.45, need: 1.2, blocks: "put" } };
const eve = { ...clone(A.SNX), phase: "WAITING", position: null, trades: [], weekend: { night: true, days: 3, trend: null, said: null, why: null }, yesterday: wk.yesterday };
console.log(JSON.stringify({ snx: { admin: { wk, eve }, user: { wk: std("SNX_V1", clone(wk)), eve: std("SNX_V1", clone(eve)) } }, now: A.NOW / 1000, ltp: A.LTP, admin: open, user: Object.fromEntries(Object.entries(open).map(([id, d]) => [id, std(id, clone(d))])) }));
"""
D = json.loads(subprocess.run(["node", "--input-type=module", "-e", JS], cwd=FRONT, capture_output=True, text=True, check=True).stdout)
NAME = {"IC_V2": "Icarus", "TSG_V1": "Tigris", "TSG_V2": "Tigris 2", "TMA_V1": "Tomahawk", "TMA_V2": "Timberwolf", "VET_V1": "Velvet", "ORB_V1": "Outrider", "EMC_V1": "Ember", "BRK_V1": "Breaker",
        "SCALP_V1": "Scala", "SCALP_V3": "Scenic", "SCALP_V5": "Scribe", "HA_V1": "Harbor", "BB_V3": "Beacon", "SNX_V1": "Sphinx"}   # ── BB3_PAPER_20261226 ── ── SNX_V1_20261228 ──
IDS, LIVE = list(NAME), {"IC_V2", "TMA_V1", "TMA_V2", "EMC_V1", "BRK_V1", "SCALP_V3", "HA_V1"}
STATE = {"TSG_V1": "tsg_v1", "TSG_V2": "tsg_v2", "VET_V1": "vet", "ORB_V1": "orb_v1", "EMC_V1": "emc_v1", "BRK_V1": "brk", "SCALP_V3": "scalp_v3", "SCALP_V5": "scalp_v5", "BB_V3": "bb_v3", "SNX_V1": "snx"}
PANEL = "[data-testid=strategy-panel]"
card = lambda sid: f"[data-testid=calm-card][data-strategy={sid}]"
# a level, a limit or a time of a rule in the admin's answers, as a page could write it
RULES = ["136.30", "124.95", "67.83", "287.10", "38.30", "99.70", "14.25", "213.00", "25,439", "35,000", "3,500", "218.00", "87.00", "243.00", "15:15", "14:30", "12:00", "volatility", "41230011", "41230019", "ADJ", "NOON", "opening range", "stop price",
         "631.13", "58,290.40", "57,810.15", "612.50", "SuperTrend", "weekend",   # ── BB3_PAPER_20261226 ── Beacon's stop, levels and rule words
         "534.30", "84,790.40", "83,980.15", "15:14", "15:11", "09:16", "Range break", "Morning breakout", "Evening trade", "gauge", "Gauge",   # ── SNX_V1_20261228 ── Sphinx's
         "Weekend trade", "Weekend reading", "hourly candle", "usual day range"]   # ── SNX_WEEKEND_20261229 ──


def day(sid, **k):
    book = "LIVE" if sid in LIVE else "PAPER"
    r = dict(copy.deepcopy(FLEET["strategies"][0]), id=sid, book=book, key=f"{sid}:{book}", mode=book, state="OPEN", open_legs=2, closed_trades=0, carried=False, realised=0, unrealised=4120, charges=0, stop=None, first_entry_ts=int(D["now"]) - 7200,
             last_event={"ts": int(D["now"]) - 7200, "kind": "entry", "reason": None, "text": "Sold 25450 CE and 24800 PE"}, peak=5000)
    r.update(k)
    return dict(r, gross=r["realised"] + r["unrealised"], net=r["realised"] + r["unrealised"] - r["charges"])


def feed(rows=None):
    return dict(FLEET, strategies=rows or [day(s) for s in IDS], idle=[])


def page(b, size=WIDE, level="admin", more=None, **k):
    """The Dashboard with every strategy in a trade. .state holds the answers: change one and the next read brings it."""
    st = copy.deepcopy(D["admin" if level == "admin" else "user"])
    elig = {s: {"eligible": s in LIVE, "mode": "LIVE" if s in LIVE else "PAPER", "reason": "", "in_flight": False} for s in IDS}
    a = {"**/system/license": lambda: {"status": "VALID", "valid": True, "ui_level": level, "strategies": ["*"], "plan": "PRO"}, "**/api/strategies/visibility": lambda: {"ok": True, "hidden": []},
         "**/api/kill/eligibility": lambda: elig, "**/ltp_snapshot": lambda: D["ltp"], "**/api/ic/IC_V2/state": lambda: st["IC_V2"], "**/api/ic/*/closed": lambda: {"groups": [], "today_net": 0}, "**/api/closed/*": lambda: {"groups": [], "today_net": 0}}
    for sid in IDS:
        cfg = st[sid].get("config") or {"trade_execution_mode": "LIVE" if sid in LIVE else "PAPER", "quantity": {"lots": 1}}
        a[f"**/api/config?strategy_id={sid}"] = lambda c=cfg, s=sid: {"strategy_id": s, "config": c}
    for sid, path in STATE.items():
        a[f"**/api/{path}/state"] = lambda s=sid: st[s].get("state", st[s])
    for sid, path in (("TMA_V1", "tma"), ("TMA_V2", "tma2")):
        a[f"**/api/{path}/trades*"] = lambda s=sid: {"trades": st[s]["trades"]}
        a[f"**/api/{path}/status"] = lambda s=sid: st[s]["status"]
    a.update({"**/api/scalp_v1/state": lambda: st["SCALP_V1"]["slots"], "**/selection/current*": lambda: st["SCALP_V1"]["selection"], "**/api/selection/current*": lambda: st["HA_V1"]["selection"],
              "**/api/trade_side_mode*": lambda: {"mode": "BOTH"}, "**/paper_trades": lambda: st["HA_V1"]["paper"], "**/api/ha/state": lambda: st["HA_V1"]["live"]})
    a.update(more or {})
    p = Page(b, size, level=level, answers=a, **{"fleet": feed(), **k})
    p.state, p.elig = st, elig
    return p


def show(p, sid):
    """Look at another strategy: a click on its card."""
    p.pg.locator(f"{card(sid)} .calm-card-main").click()
    p.pg.wait_for_selector(f"{PANEL}[data-strategy={sid}][data-open='1']", timeout=8000)
    p.pg.wait_for_timeout(120)


def sent(p, *less):
    return [(u, json.loads(d) if d else None) for u, d in p.posts if not any(x in u for x in ("/events", "/viewer", *less))]


FIT = """(sel) => { const b = document.querySelector(sel), r = b.getBoundingClientRect(), out = [], small = [];
  for (const e of b.querySelectorAll('*')) { const q = e.getBoundingClientRect(); if (q.width && (q.right > r.right + 0.5 || q.left < r.left - 0.5)) out.push(e.textContent.slice(0, 40));
    if ([...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 11) small.push(e.textContent.slice(0, 40)); }
  return { out, small, over: document.documentElement.scrollWidth - document.documentElement.clientWidth, cut: [...b.querySelectorAll('td, span, div')].filter(e => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflow === 'hidden' && e.textContent.trim()).map(e => e.textContent.slice(0, 40)),
    low: [...b.querySelectorAll('button')].filter(e => !e.closest('[data-testid=panel-details]') && e.offsetHeight < 44).map(e => e.textContent) }; }"""


def widths(b):
    bad, low = {}, {}
    for size in ((1440, 900), (1100, 720), (430, 932), (390, 844), (360, 740)):
        p = page(b, size)
        for sid in IDS:
            show(p, sid)
            f = p.pg.evaluate(FIT, PANEL)
            if f["out"] or f["small"] or f["cut"] or f["over"] > 0:
                bad[f"{sid} at {size[0]}"] = f
            if size[0] < 480 and (f["low"] or p.pg.locator(f"{PANEL} table").count()):
                low[f"{sid} at {size[0]}"] = f["low"]
            if size[0] in (1100, 390) and sid in ("IC_V2", "TMA_V2", "VET_V1", "TSG_V2"):
                p.shot(f"{sid}-{size[0]}")
        ok = p.close()
        if ok is not True:
            bad[size[0]] = ok
    check("TC-UIPAN-0121", not bad, "every strategy's panel fits at 1440, 1100, 430, 390 and 360 points: nothing sticks out, is cut or is below 11 px, the page never scrolls sideways", bad)
    check("TC-UIPAN-0122", not low, "on a phone the closing buttons are at least 44 points high and the legs are no table", low)


def standard(b):
    leaks, odd = {}, {}
    for size in (WIDE, PHONE):
        p = page(b, size, level="user")
        for sid in IDS:
            show(p, sid)
            html = re.sub(r' style="[^"]*"', "", p.pg.locator("[data-testid=calm-focus]").inner_html())
            hit = [r for r in RULES if re.search(rf"(?<![\d,.]){re.escape(r)}(?!\d|[.,]\d)", html)]
            if hit:
                leaks[f"{sid} at {size[0]}"] = hit
            text = p.text(PANEL)
            if NAME[sid] not in text or sid.replace("_", " ") in text or p.pg.locator(f"{PANEL} [data-testid=panel-details]").count():
                odd[sid] = text[:200]
        p.shot(f"user-{size[0]}")
        p.close()
    check("TC-UIPAN-0123", not leaks, "a standard user's page (text, tooltips, attributes) holds no stop, target, level, limit or time of a rule, for every strategy", leaks)
    check("TC-UIPAN-0124", not odd, "it names the strategy by its code name only and has no details", odd)


def sphinx(b):
    """── SNX_WEEKEND_20261229 ── the weekend trade and the yesterday rule: an admin reads them, a standard user reads nothing of them."""
    said, bad, leak = {}, {}, {}
    for level in ("admin", "user"):
        for size in (WIDE, (1100, 720), PHONE):
            p = page(b, size, level=level)
            show(p, "SNX_V1")
            for scene in ("wk", "eve"):
                p.state["SNX_V1"] = copy.deepcopy(D["snx"][level][scene])
                p.tick(4100, 700)
                more = p.pg.locator(f"{PANEL} [data-testid=panel-details] button[aria-expanded=false]")
                if level == "admin" and more.count():
                    more.first.click()
                    p.pg.wait_for_timeout(200)
                t = p.text(PANEL)
                f = p.pg.evaluate(FIT, PANEL)
                f["out"] = [x for x in f["out"] if x.strip() != "›"]          # the arrow of the open Details, turned by 90 degrees
                if f["out"] or f["small"] or f["cut"] or f["over"] > 0:
                    bad[f"{level} {scene} at {size[0]}"] = f
                if level == "admin":
                    said[f"{scene} at {size[0]}"] = t
                elif re.search("eekend|esterday|09:20|15:14|hourly|upward|over the break", t):
                    leak[f"{scene} at {size[0]}"] = t
                p.shot(f"sphinx-{level}-{scene}-{size[0]}")
            p.close()
    check("TC-SPHUI-0098", all("Weekend trade: held over the break, sold at 09:20 of the next session. It has no stop." in t for k, t in said.items() if k.startswith("wk"))
          and all("an upward break of the range" in t and "taken at 15:14; the next session is 3 days away" in t and "no puts today in the morning breakout and the range break" in t for k, t in said.items() if k.startswith("eve")),
          "Sphinx for an admin: the option held over the weekend, the weekend reading that comes today, and the side the yesterday rule leaves out", said)
    check("TC-SPHUI-0099", not bad and not leak, "it fits at 1440, 1100 and 390 points; a standard user reads not a word of the weekend trade or the yesterday rule", (bad, leak))


def question(p):
    return re.sub(r"\s+", " ", p.pg.locator("[data-testid=ask]").inner_text())


def close_one(b):
    p = page(b, more={"**/api/ic/IC_V2/square_off": lambda: {"ok": True, "closed": 5}})
    show(p, "IC_V2")
    p.press("Close this trade")
    q = question(p)
    check("TC-UIPAN-0125", sent(p) == [] and "Close Icarus now?" in q and "legs are open" in q and "Sold 25,450 CE" in q.replace("sold", "Sold") and "Icarus stays LIVE" in q, "\"Close this trade\" only asks: what is open and what comes after", (sent(p), q))
    p.shot("question")
    p.pg.locator("[data-testid=ask-cancel]").click()
    p.pg.wait_for_timeout(300)
    check("TC-UIPAN-0126", sent(p) == [] and not p.pg.locator("[data-testid=ask]").count(), "\"Stay in the trade\" sends nothing", sent(p))
    p.press("Close this trade")
    p.pg.locator("[data-testid=ask-close]").dblclick()
    p.pg.wait_for_timeout(500)
    check("TC-UIPAN-0127", sent(p) == [("/api/ic/IC_V2/square_off", None)], "a confirmed press, even a double click, is one call to the strategy's own close route", sent(p))
    p.state["IC_V2"] = dict(p.state["IC_V2"], group=None, latched_today=True)
    p.fleet = feed([day(s) for s in IDS if s != "IC_V2"] + [day("IC_V2", state="CLOSED", open_legs=0, closed_trades=1, realised=4120, unrealised=0)])
    p.tick(5100, 900)
    t = p.text(PANEL)
    check("TC-UIPAN-0128", "Closed." in t and "Close this trade" not in t and p.pg.locator(PANEL).get_attribute("data-open") == "0", "when the legs are gone it says \"Closed.\" and the button is gone", t)
    p.close()


def kill(b):
    rep = {"ok": False, "strategy_id": "TMA_V2", "closed": 1, "held": 2, "remaining": 1, "mode_flipped": False, "detail": ["raw text"], "watching": True}
    p = page(b, more={"**/api/kill/TMA_V2": lambda: rep})
    show(p, "TMA_V2")
    check("TC-UIPAN-0129", not p.pg.get_by_role("button", name="Close this trade", exact=True).count() and "KILL" not in p.text("[data-testid=calm-focus]"), "Timberwolf has no close route of its own: one button, \"Close it and go to paper\", and no KILL bar above", p.text(PANEL))
    p.press("Close it and go to paper")
    q = question(p)
    p.pg.locator("[data-testid=ask-kill]").click()
    p.pg.wait_for_timeout(500)
    r = p.text("[data-testid=close-result]")
    check("TC-UIPAN-0130", [u for u, _ in sent(p)] == ["/api/kill/TMA_V2"] and "real orders" in q and "on PAPER afterwards" in q, "it asks, then sends the KILL once", (sent(p), q))
    show(p, "VET_V1")
    show(p, "TMA_V2")
    check("TC-UIPAN-0131", r and "still" in r and p.text("[data-testid=close-result]") == r, "not everything closed: said in words, and still there after a look at another strategy", (r, p.text("[data-testid=close-result]")))
    p.shot("kill-stuck")
    p.press("Dismiss")
    check("TC-UIPAN-0132", not p.pg.locator("[data-testid=close-result]").count(), "\"Dismiss\" takes it away")
    p.close()


def turn_off(b):
    saved = {}
    p = page(b, more={"**/api/tsg_v1/square_off": lambda: {"ok": True, "closed": 4}, "**/api/save_config": lambda: {"status": "ok", "strategy_id": "TSG_V1", "saved": {"trade_execution_mode": "OFF"}}})
    show(p, "TSG_V1")
    p.press("Close it and turn off")
    q = question(p)
    p.pg.locator("[data-testid=ask-off]").click()
    p.pg.wait_for_timeout(800)
    got = sent(p)
    check("TC-UIPAN-0133", "no order is sent" in q and [u for u, _ in got] == ["/api/tsg_v1/square_off", "/api/save_config"] and got[1][1]["config"] == {"trade_execution_mode": "OFF", "quantity": {"lots": 1}},
          "a paper trade: closed by its own route, then the stored settings with only the mode set to OFF", (q, got, saved))
    show(p, "VET_V1")
    t = p.text(PANEL)
    check("TC-UIPAN-0134", "Close" not in t.split("Details")[0].replace("Closed today", ""), "a paper trade without a close route has no button, as today", t)
    p.close()


def on_card(b):
    geo = "(s) => [document.querySelector(s).getBoundingClientRect().height, document.documentElement.scrollHeight, document.querySelector('[data-testid=calm-focus]').getBoundingClientRect().top + scrollY]"
    grow = {}
    for size in (WIDE, PHONE):
        p = page(b, size, more={"**/api/orb_v1/square_off": lambda: {"ok": True, "closed": 1}})
        show(p, "TMA_V2")
        with_, c = p.pg.evaluate(geo, card("ORB_V1")), p.pg.locator(f"{card('ORB_V1')} [data-testid=card-close]")
        box = c.bounding_box()
        if size == PHONE:
            check("TC-UIPAN-0135", box["height"] >= 43.5, "phone: the card's button can be hit with a thumb", box)
        else:
            check("TC-UIPAN-0136", not p.pg.locator(f"{card('VET_V1')} [data-testid=card-close]").count(), "no button on a card that no button could close")
        p.pg.add_style_tag(content="[data-testid=card-close] { display: none !important; }")
        without = p.pg.evaluate(geo, card("ORB_V1"))
        if with_ != without:
            grow[size[0]] = (with_, without)
        p.close()
    check("TC-UIPAN-0137", not grow, "the card and the page are as high with the button as without it", grow)
    p = page(b, more={"**/api/orb_v1/square_off": lambda: {"ok": True, "closed": 1}})
    show(p, "TMA_V2")
    p.pg.locator(f"{card('ORB_V1')} [data-testid=card-close]").click()
    p.pg.wait_for_timeout(400)
    asked = (sent(p), question(p))
    p.shot("card-question")
    p.pg.locator("[data-testid=ask-close]").click()
    p.pg.wait_for_timeout(500)
    check("TC-UIPAN-0138", asked[0] == [] and "Close this trade" in asked[1] and "Close it and turn off" in asked[1] and sent(p) == [("/api/orb_v1/square_off", None)] and p.pg.locator(PANEL).get_attribute("data-strategy") == "TMA_V2",
          "\"Close…\" on a card asks the same question with the same choices, sends one call, and does not switch the panel", (asked, sent(p)))
    p.close()
    p = page(b, (280, 240))
    check("TC-UIPAN-0139", p.pg.locator("[data-testid=calm-card]").count() > 0 and not p.pg.locator("[data-testid=card-close]").count(), "no closing button on a car display")
    p.close()


def right_trade(b):
    """What is on the screen, what is closed and what the question says is the same trade."""
    calls = {"**/api/tsg_v2/square_off": lambda: {"ok": True, "closed": 4}, "**/api/emc_v1/square_off": lambda: {"ok": True, "closed": 1}, "**/api/kill/EMC_V1": lambda: {"ok": True, "strategy_id": "EMC_V1", "closed": 1, "held": 1, "remaining": 0, "mode_flipped": True, "detail": []}}
    twin = [day("TSG_V2", book=x, key=f"TSG_V2:{x}", mode="PAPER_LIVE", open_legs=4) for x in ("LIVE", "PAPER")]
    for size in (WIDE, PHONE):
        p = page(b, size, more=calls, fleet=feed(twin + [day("ORB_V1")]))
        n = {}
        for f in ("PAPER", "LIVE"):
            p.pg.locator(f"[data-filter={f}]").click()
            p.pg.wait_for_timeout(200)
            n[f] = [p.pg.locator(f"{card(s)} [data-testid=card-close]").count() for s in ("TSG_V2", "ORB_V1")]
        p.pg.locator(f"{card('TSG_V2')} [data-testid=card-close]").click()
        p.pg.wait_for_timeout(400)
        q = question(p)
        check(f"TC-UIPAN-{'0167' if size == WIDE else '0168'}", n == {"PAPER": [0, 1], "LIVE": [1, 0]} and "real orders" in q and "no order is sent" not in q and sent(p) == [],
              f"LIVE + PAPER at {size[0]} px, filter on Paper: the paper copy of an open LIVE trade has no \"Close…\", another paper trade keeps it; with the filter on Live the button says real orders", (n, q))
        p.close()
    p = page(b, more=calls)
    show(p, "EMC_V1")
    was = p.state["EMC_V1"]
    p.press("Close this trade")
    p.state["EMC_V1"] = dict(was, position=dict(was["position"], entry=95.0))
    p.tick(3100, 700)
    q = question(p)
    p.shot("question-changed")
    check("TC-UIPAN-0169", "What is open has changed" in q and not p.pg.locator("[data-testid=ask-close]").count() and sent(p) == [], "another trade began in the same contract while the question was open: the red button is gone, nothing was sent", (q, sent(p)))
    p.pg.locator("[data-testid=ask-cancel]").click()
    p.state["EMC_V1"], p.fleet = dict(was, position=None, trades=[], phase="WAITING_CROSS"), feed([day(s) for s in IDS if s != "EMC_V1"] + [day("EMC_V1", state="CLOSED", open_legs=0, closed_trades=1)])
    p.tick(5100, 900)
    p.press("Go to paper")
    q = question(p)
    p.state["EMC_V1"], p.fleet = was, feed()
    p.tick(5100, 900)
    q2 = question(p)
    check("TC-UIPAN-0170", "The app shows no open trade" in q and "real orders" in q and "What is open has changed" in q2 and not p.pg.locator("[data-testid=ask-paper]").count() and sent(p) == [], "a trade began while \"Go to paper\" was asked: the question goes, nothing was sent", (q, q2, sent(p)))
    p.close()


def app_settings(p):
    p.pg.evaluate("location.hash = '#/settings'")
    p.pg.get_by_text("App Settings", exact=True).first.click(timeout=8000)
    p.pg.wait_for_selector("[data-testid=panel-choice]", timeout=8000)


def old_new(b):
    p = page(b)
    app_settings(p)
    row = p.text("[data-testid=panel-choice]")
    p.pg.locator("[data-testid=panel-choice] [data-value=old]").click()
    p.pg.evaluate("location.hash = '#/'")
    p.pg.wait_for_selector("[data-testid=calm-focus]", timeout=8000)
    p.tick(1000, 800)
    t = p.text("[data-testid=calm-focus]")
    check("TC-UIPAN-0140", "The old one stays for one more version." in row and not p.pg.locator(PANEL).count() and "KILL" in t, "Settings, \"Strategy panel: Old\": the KILL bar and the strategy's own panel are back", (row, t[:300]))
    app_settings(p)
    p.pg.locator("[data-testid=panel-choice] [data-value=new]").click()
    p.pg.evaluate("location.hash = '#/'")
    p.pg.wait_for_selector(PANEL, timeout=8000)
    check("TC-UIPAN-0141", "KILL" not in p.text("[data-testid=calm-focus]"), "\"New\" brings the one panel again, without the KILL bar")
    p.close()
    p = page(b, level="user")
    app_settings(p)
    check("TC-UIPAN-0142", p.pg.locator("[data-testid=panel-choice]").count() == 1, "a standard user has the choice too")
    p.close()


def rail(b):
    off = {"trade_execution_mode": "OFF", "quantity": {"lots": 1}}
    p = page(b, layout="legacy", more={"**/api/config?strategy_id=ORB_V1": lambda: {"strategy_id": "ORB_V1", "config": off}})
    tags = {s: p.pg.locator("[data-mode]", has_text="").evaluate_all("(els, n) => els.filter(e => (e.closest('button') || document.createElement('i')).textContent.includes(n)).map(e => e.dataset.mode)", n) for s, n in (("TMA_V2", "TMA_V2"), ("TSG_V1", "TSG_V1"), ("ORB_V1", "ORB_V1"))}
    check("TC-UIPAN-0143", tags["TMA_V2"][:1] == ["LIVE"] and tags["TSG_V1"][:1] == ["PAPER"] and tags["ORB_V1"][:1] == ["OFF"], "the list of strategies says LIVE, PAPER or OFF; a strategy that is off is not called paper", tags)
    p.shot("rail")
    p.close()


CONTRAST = """(sel) => { const rgb = (c) => { const m = c.match(/[\\d.]+/g).map(Number); return m.length > 3 ? m : [...m, 1]; }, lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const mix = (a, b) => [0, 1, 2].map(i => a[i] * a[3] + b[i] * (1 - a[3])).concat(1), back = (e) => { const s = []; for (; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c[3] > 0) { s.push(c); if (c[3] === 1) break; } } let r = [0, 0, 0, 1]; while (s.length) r = mix(s.pop(), r); return r; };
  const seen = {}; for (const e of document.querySelector(sel).querySelectorAll('*')) { if (![...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue; const cs = getComputedStyle(e), b = back(e), f = mix(rgb(cs.color), b), a = lum(f), z = lum(b), r = (Math.max(a, z) + 0.05) / (Math.min(a, z) + 0.05); if (r < 3) seen[e.textContent.slice(0, 30)] = +r.toFixed(2); }
  return seen; }"""


def themes(b):
    bad = {}
    for th in ("dark", "light", "terminal", "kolam", "arcade", "thalapathy"):
        p = page(b, theme=th)
        for sid in ("TMA_V2", "IC_V2", "ORB_V1", "EMC_V1"):
            show(p, sid)
            c = p.pg.evaluate(CONTRAST, PANEL)
            if c:
                bad[f"{th} {sid}"] = c
        p.shot(th)
        p.close()
    check("TC-UIPAN-0144", not bad, "every text of the panel can be read on its background in all six themes (contrast 3 or more)", bad)


def moves(b):
    p = page(b)
    show(p, "VET_V1")
    geo = f"() => [document.querySelector('{PANEL}').getBoundingClientRect().height, document.querySelector('{PANEL} [data-bar=premium]').dataset.progress]"
    a = p.pg.evaluate(geo)
    for k in ("mark",):
        p.state["VET_V1"]["position"][k] = None
    keep = D["ltp"].pop("NIFTY26N2424700PE")
    p.tick(5000, 700)
    c = p.pg.evaluate(geo)
    D["ltp"]["NIFTY26N2424700PE"] = keep
    check("TC-UIPAN-0145", a[1] != "" and abs(a[0] - c[0]) <= 1, "the panel keeps its height while a price is missing", (a, c))
    p.close()
    p = page(b, fleet=feed([day("IC_V2", open_legs=4, closed_trades=1, realised=15132, unrealised=3364, charges=412)] + [day(s) for s in IDS if s != "IC_V2"]))
    show(p, "IC_V2")
    t = p.text("[data-testid=today-strip]")
    check("TC-UIPAN-0146", t == "Icarus IC V2 today, live +₹18,496 +₹15,132 of it closed earlier · +₹18,084 after ₹412 of charges", "today's line above the panel: the figure, what was closed earlier, what is left after charges", t)
    p.close()


if __name__ == "__main__":
    run(widths, standard, sphinx, close_one, kill, turn_off, on_card, right_trade, old_new, rail, themes, moves)
