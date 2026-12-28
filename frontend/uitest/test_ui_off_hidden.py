"""
test_ui_off_hidden.py — OFF_HIDDEN_20261117 (TD-009) + CRYPTO_ADMIN_20261117,
headless Chrome on the BUILT frontend.

TD-009: a strategy switched OFF (and flat, no trade today) is not shown on the
Dashboard; on Trades and
Analytics two or more such strategies sit under one "Others" chip that opens on
click; one alone keeps its own chip; "All" still counts their history.
Crypto Lab: admin only.

The real GET /api/strategies/visibility route runs (its two seams — config
mode and today's activity — are set by the test). Trades / history / fleet
feed answers are fixtures. Throw-away HOME, port 47321 (close the app).

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_off_hidden.py   [CHROME=/path/to/chrome]
"""
import json
import os
import sys
import time
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
import app.api.strategy_visibility_routes as V                         # noqa: E402

# the real route, ahead of ui_server's catch-all
U.app.include_router(V.router)
_r = U.app.router.routes.pop()
U.app.router.routes.insert(0, _r)

MODES = {}
ACT = {"open": set(), "today": set()}
V._mode_of = lambda sid: MODES.get(sid, "PAPER")
V._activity = lambda: {"open": set(ACT["open"]), "today": set(ACT["today"])}

U.start()
from playwright.sync_api import sync_playwright                        # noqa: E402

CHROME = os.environ.get("CHROME") or next((p for p in ("/usr/bin/google-chrome",
          "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome") if os.path.exists(p)), None)
BASE = "http://127.0.0.1:47321/"
SETTINGS = U.app_settings_api.SETTINGS_FILE
NOW = int(time.time())
fails = []
N = [0]


def check(tc, cond, msg):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}")
    if not cond:
        fails.append(tc)


def wait_for(fn, timeout=12.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def settings(**kw):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps({"pages": {"backtest": True, "crypto_lab": True}, "dashboard_layout": "classic", **kw}))


def scenario_many():
    """SCALP_V1, BB_V1, EMC_V1 OFF and idle → hidden. TMA_V2 OFF but holds a carried
    position, HA_V1 OFF but traded today → visible. IC_V2 LIVE and open."""
    MODES.clear()
    MODES.update({"SCALP_V1": "OFF", "BB_V1": "OFF", "EMC_V1": "OFF", "TMA_V2": "OFF", "HA_V1": "OFF", "IC_V2": "LIVE"})
    ACT["open"] = {"IC_V2", "TMA_V2"}
    ACT["today"] = {"IC_V2", "TMA_V2", "HA_V1"}


def scenario_one():
    MODES.clear()
    MODES.update({"SCALP_V1": "OFF", "IC_V2": "LIVE"})
    ACT["open"], ACT["today"] = {"IC_V2"}, {"IC_V2"}


def row(sid, book, state, mode):
    return {"id": sid, "book": book, "key": f"{sid}:{book}", "mode": mode, "state": state,
            "open_legs": 1 if state == "OPEN" else 0, "closed_trades": 1 if state == "CLOSED" else 0,
            "carried": False, "realised": 0.0, "unrealised": 100.0, "gross": 100.0, "charges": 0.0, "net": 100.0,
            "ltp_missing": 0, "approx": False, "marks_stale": 0, "mark_asof": None, "stop": None,
            "first_entry_ts": NOW - 600, "last_event": None, "peak": 100.0, "trough": 0.0, "path": [],
            "week": {"net": 0, "trades": 0, "approx": False}, "month": {"net": 0, "trades": 0, "approx": False}}


FLEET = {"ok": True, "server_ts": NOW, "day": "x",
         "session": {"open_min": 555, "close_min": 930, "now_min": 600, "market_open": False},
         "strategies": [row("IC_V2", "LIVE", "OPEN", "LIVE"), row("TMA_V2", "PAPER", "OPEN", "OFF"),
                        row("HA_V1", "PAPER", "CLOSED", "OFF")],
         "idle": [{"id": "SCALP_V1", "mode": "OFF"}, {"id": "BB_V1", "mode": "OFF"},
                  {"id": "EMC_V1", "mode": "OFF"}, {"id": "TSG_V1", "mode": "PAPER"}],
         "totals": {}, "paths": {}, "fleet": 7, "active": 3}


def trade(i, name, state="CLOSED"):
    return {"paper_trade_id": f"T{i}", "strategy_name": name, "trade_mode": "PAPER", "symbol": f"NIFTY{i}CE",
            "trade_direction": "SELL", "qty": 65, "lots": 1, "entry_price": 100.0, "exit_price": 90.0,
            "exit_reason": "TP", "entry_time": NOW - 3600, "exit_time": NOW - 1800 if state == "CLOSED" else None,
            "state": state, "pnl_value": 650.0, "total_charges": 50.0, "net_pnl": 600.0}


TRADES = [trade(1, "SCALP_V1"), trade(2, "SCALP_V1"), trade(3, "BB_V1"), trade(4, "EMC_V1"),
          trade(5, "IC_V2", "OPEN"), trade(6, "HA_V1")]
HISTORY_CALLS = []


def open_app(browser, *, admin=True, path="", focus=None):
    U.LICENSE["ui_level"] = "admin" if admin else "user"
    U.LICENSE["strategies"] = ["*"] if admin else ["IC_V2", "TMA_V2", "TSG_V1", "VET_V1"]
    ctx = browser.new_context(viewport={"width": 1500, "height": 950})
    pg = ctx.new_page()
    pg._errors = []
    pg.on("pageerror", lambda e: pg._errors.append(str(e)[:300]))
    if focus:
        pg.add_init_script(f"localStorage.setItem('scalp.strategyHost.focusId','{focus}')")
    pg.route("**/api/fleet/today", lambda r: r.fulfill(json=FLEET))
    pg.route("**/paper_trades", lambda r: r.fulfill(json={"open": [t for t in TRADES if t["state"] == "OPEN"],
                                                         "closed": [t for t in TRADES if t["state"] == "CLOSED"]}))

    def hist(r):
        HISTORY_CALLS.append(parse_qs(urlparse(r.request.url).query).get("strategy_id", [None])[0])
        r.fulfill(json=[])
    pg.route("**/trades/history*", hist)
    pg.goto(BASE + path, wait_until="domcontentloaded")
    wait_for(lambda: pg.locator("nav a[href='#/settings']").count() > 0, 20)
    wait_for(lambda: pg.locator("nav a[href='#/settings']").first.inner_text().strip() != "", 30)   # boot overlay gone
    time.sleep(1.5)
    return ctx, pg


def nav(pg):   # one atomic read: a link vanishing mid-read must not stall the check
    return pg.evaluate("[...document.querySelectorAll('nav a')].map(a => a.getAttribute('href'))")


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    errs = []

    # ── backend route through the app ──────────────────────────────────
    scenario_many()
    settings()
    ctx, pg = open_app(browser)
    vis = pg.evaluate("fetch('/api/strategies/visibility').then(r => r.json())")
    check("TC-OFFH-0008", sorted(vis["hidden"]) == ["BB_V1", "EMC_V1", "SCALP_V1"]
          and vis["strategies"]["TMA_V2"]["off"] and not vis["strategies"]["TMA_V2"]["hidden"]
          and vis["strategies"]["HA_V1"]["off"] and not vis["strategies"]["HA_V1"]["hidden"],
          f"route: hidden = OFF + flat + no trade today ({vis['hidden']}); OFF with a position / a trade today stays visible")

    # ── Modern dashboard ───────────────────────────────────────────────
    wait_for(lambda: "Tigris" in pg.locator(".flb-chip").first.inner_text())
    chips = [c.inner_text().replace("\n", " ") for c in pg.locator(".flb-chip").all()]
    names = " | ".join(chips)
    check("TC-OFFH-0009", "Tigris" in names
          and not any(x in names for x in ("Scala", "Bobbin", "SCALP V1", "BB V1", "EMC V1", "Ember")),
          f"Modern dashboard idle chips: no Scalp V1 / BB V1 / Ember (OFF, flat); TSG (paper) kept ({chips})")
    body = pg.locator("body").inner_text()
    check("TC-OFFH-0010", "of 4 traded today" in body.replace("\n", " ") or " of 4" in body,
          "traded-today count is 'of 4' (3 active + 1 idle), hidden strategies not counted")
    errs += pg._errors
    ctx.close()

    ctx, pg = open_app(browser, focus="SCALP_V1")
    time.sleep(1.0)
    body = pg.locator("body").inner_text()
    check("TC-OFFH-0013", "has no panel on the Dashboard" not in body and "Scala" not in body,
          "remembered focus on a hidden strategy falls back to a visible one, no 'no panel' note")
    errs += pg._errors
    ctx.close()

    # ── Legacy dashboard rail ──────────────────────────────────────────
    settings(dashboard_layout="legacy")
    ctx, pg = open_app(browser)
    tag = lambda sid: pg.get_by_text(sid, exact=True).count()          # ── UI_ONE_LOOK_20261225 ── the id is a tag of its own beside the mode
    wait_for(lambda: tag("IC_V2") > 0)
    check("TC-OFFH-0014", tag("IC_V2") and tag("TMA_V2") and tag("HA_V1") and not tag("SCALP_V1") and not tag("BB_V1"),
          "Legacy rail: Scalp V1 and BB V1 (OFF, flat) gone; TMA V2 (OFF, open) and HA (OFF, traded today) kept")
    errs += pg._errors
    ctx.close()
    settings()

    # ── Trades page ────────────────────────────────────────────────────
    ctx, pg = open_app(browser, path="#/paper-trades")
    # ── UI_TRADES_20261225 ── (TD-359) Trades and Analytics share one list of strategies: it opens under the button "All strategies"
    listed = lambda: [b.get_attribute("data-strat") for b in pg.locator("[data-testid=strat-tabs] [data-strat]").all()]
    open_list = lambda: (pg.locator("[data-testid=strat-tabs]").count() or pg.locator("[data-testid=strat-open]").click(), wait_for(lambda: pg.locator("[data-testid=strat-tabs]").count() == 1))
    shown = lambda: pg.locator("[data-figure=Trades]").inner_text().split("\n")
    wait_for(lambda: pg.locator("[data-trade]").count() > 0)
    open_list()
    wait_for(lambda: pg.locator("[data-testid=strat-others]").count() == 1)
    tabs = listed()
    oth = pg.locator("[data-testid=strat-others]")
    check("TC-OFFH-0015", oth.count() == 1 and "Others · 3" in oth.inner_text() and oth.get_attribute("aria-expanded") == "false"
          and set(tabs) == {"ALL", "IC_V2", "HA_V1"},
          f"Trades: Scala, Bobbin and Ember under one closed 'Others · 3'; Icarus and Harbor (traded today) keep their line ({tabs})")
    all_cnt = pg.locator("[data-strat=ALL]").inner_text()
    check("TC-OFFH-0016", all_cnt.strip().endswith("6") and oth.inner_text().strip().endswith("4"),
          f"'All strategies' still counts the OFF strategies' trades (6); Others shows 4 ({all_cnt!r} / {oth.inner_text()!r})")
    oth.click()
    ok = wait_for(lambda: pg.locator("[data-testid=strat-others-group] [data-strat]").count() == 3)
    grp = [b.get_attribute("data-strat") for b in pg.locator("[data-testid=strat-others-group] [data-strat]").all()]
    check("TC-OFFH-0017", ok and set(grp) == {"SCALP_V1", "BB_V1", "EMC_V1"},
          f"click Others → its three strategies appear ({grp})")
    pg.locator("[data-testid=strat-others-all]").click()
    ok = wait_for(lambda: shown()[1:] == ["4", "0 open, 4 closed"])
    check("TC-OFFH-0018", ok and pg.locator("[data-testid=strat-others-all]").get_attribute("aria-pressed") == "true",
          f"'All others' selects the three → 4 trades shown ({shown()})")
    pg.locator("[data-testid=strat-others-group] [data-strat=BB_V1]").click()
    ok = wait_for(lambda: shown()[1] == "1")
    open_list()
    check("TC-OFFH-0019", ok and pg.locator("[data-testid=strat-others]").get_attribute("aria-expanded") == "true",
          f"pick one strategy inside Others (Bobbin) → 1 trade; the group stays open while it is selected ({shown()})")
    errs += pg._errors
    ctx.close()

    scenario_one()
    ctx, pg = open_app(browser, path="#/paper-trades")
    wait_for(lambda: pg.locator("[data-trade]").count() > 0)
    open_list()
    tabs = listed()
    check("TC-OFFH-0020", pg.locator("[data-testid=strat-others]").count() == 0 and "SCALP_V1" in tabs,
          f"only ONE OFF strategy (Scala) → no Others, it keeps its own line ({tabs})")
    errs += pg._errors
    ctx.close()

    # ── Analytics ──────────────────────────────────────────────────────
    scenario_many()
    HISTORY_CALLS.clear()
    ctx, pg = open_app(browser, path="#/analytics")
    wait_for(lambda: len(HISTORY_CALLS) > 0)
    open_list()
    ok = wait_for(lambda: pg.locator("[data-testid=strat-others]").count() == 1)
    tabs = listed()
    check("TC-OFFH-0021", ok and "Others · 3" in pg.locator("[data-testid=strat-others]").inner_text() and not {"SCALP_V1", "BB_V1", "EMC_V1"} & set(tabs) and "HA_V1" in tabs,
          f"Analytics: Scala, Bobbin and Ember under 'Others · 3'; Harbor (traded today) keeps its line ({tabs})")
    check("TC-OFFH-0022", None in HISTORY_CALLS,
          f"Analytics 'All strategies' loads history with no strategy filter, so OFF history still counts ({HISTORY_CALLS[:4]})")
    pg.locator("[data-testid=strat-others]").click()
    wait_for(lambda: pg.locator("[data-testid=strat-others-all]").count() == 1)
    HISTORY_CALLS.clear()
    pg.locator("[data-testid=strat-others-all]").click()
    wait_for(lambda: len(set(HISTORY_CALLS)) >= 3)
    check("TC-OFFH-0023", {"SCALP_V1", "BB_V1", "EMC_V1"} == {x for x in HISTORY_CALLS if x},
          f"'All others' loads exactly those strategies' history ({sorted(set(x for x in HISTORY_CALLS if x))})")
    errs += pg._errors
    ctx.close()

    # ── fail-open: route missing → nothing hidden ──────────────────────
    ctx, pg = open_app(browser, path="#/paper-trades")
    ctx.close()
    U.LICENSE["ui_level"] = "admin"
    ctx = browser.new_context(viewport={"width": 1500, "height": 950})
    pg = ctx.new_page()
    pg.route("**/api/strategies/visibility", lambda r: r.fulfill(status=404, body="{}"))
    pg.route("**/api/fleet/today", lambda r: r.fulfill(json=FLEET))
    pg.goto(BASE, wait_until="domcontentloaded")
    wait_for(lambda: "SCALP V1" in " ".join(c.inner_text() for c in pg.locator(".flb-chip").all()), 20)   # ── UI_CHECK2_20261228 ── one name for a strategy: "Scala SCALP V1"
    names = " | ".join(c.inner_text() for c in pg.locator(".flb-chip").all())
    check("TC-OFFH-0024", "SCALP V1" in names,
          "older backend without the route → nothing hidden (fail-open): Scalp V1 chip shown")
    ctx.close()

    # ── Crypto Lab admin-only ──────────────────────────────────────────
    settings()   # every page switched on
    ctx, pg = open_app(browser, admin=False)
    check("TC-CRYPTO-0001", "#/crypto-lab" not in nav(pg),
          f"non-admin with Crypto Lab switched on → not in the nav ({nav(pg)})")
    pg.goto(BASE + "#/crypto-lab")
    time.sleep(1.5)
    check("TC-CRYPTO-0002", pg.locator("nav a[href='#/crypto-lab']").count() == 0 and "Crypto" not in pg.locator("body").inner_text()[:400],
          "non-admin types #/crypto-lab → Dashboard, lab not rendered")
    pg.goto(BASE + "#/settings")
    time.sleep(1.5)
    pg.get_by_text("App Settings", exact=True).first.click()
    time.sleep(1.0)
    check("TC-CRYPTO-0003", pg.locator("[data-testid=pages-rows]").count() == 0,
          "non-admin App Settings has no Pages switches at all (no page is open to non-admins)")
    errs += pg._errors
    ctx.close()
    ctx, pg = open_app(browser, admin=True)
    check("TC-CRYPTO-0004", "#/crypto-lab" in nav(pg), "admin with Crypto Lab switched on → shown")
    errs += pg._errors
    ctx.close()

    check("TC-OFFH-0025", not errs, f"no page errors ({errs[:2]})")
    browser.close()

print(f"\n{'FAIL' if fails else 'OK'}: {N[0] - len(fails)}/{N[0]} checks")
sys.exit(1 if fails else 0)
