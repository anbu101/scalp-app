"""
test_ui_settings_load.py — AUDIT_FIXES_20261224 (DEF-256): a settings page whose stored values could not
be read must say so and must not offer to save what it shows instead.
Real browser, BUILT frontend, the REAL /api/config and /api/save_config on a throw-away HOME; a failed load
is made in the browser, a damaged file on the disk. Like test_ui_car.py it may run while Scalp is open: the
page is served on a port of its own and the browser is told to send :47321 there and every other host nowhere.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_settings_load.py [--shots FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
import app.config.strategy_loader as SL                                # noqa: E402
import app.routes.config_routes as CR                                  # noqa: E402

n = len(U.app.router.routes)
U.app.include_router(CR.router)
for r in reversed(U.app.router.routes[n:]):                            # before ui_server's own quiet /api/*
    U.app.router.routes.remove(r)
    U.app.router.routes.insert(0, r)
CR._ui_masked = lambda: U.LICENSE["ui_level"] != "admin"
CR.license_state.ENTITLEMENTS.update(max_lots=10, live_trading=True)
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
U.start(PORT)
from playwright.sync_api import sync_playwright                        # noqa: E402

MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = os.environ.get("CHROME") or (MAC if os.path.exists(MAC) else "/usr/bin/google-chrome")
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
APP_SET = U.app_settings_api.SETTINGS_FILE
APP_SET.parent.mkdir(parents=True, exist_ok=True)
MSG = "Settings could not be loaded. Nothing has been changed."
FAILED = "[data-testid=settings-load-failed]"
SAVE = "[data-testid=form-save]"   # ── UI_SAY_IT_20261225 ── (TD-356) the form's own button; "Save" is the bar's button now
PAPER = "button:text-matches('^\\\\W*paper$', 'i')"
fails, N = [], [0]
DOWN, POSTS = set(), []         # what fails now: strategy ids or route names; every save the page sent


def check(tc, cond, msg, d=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + ("" if cond else f"  [{str(d)[:300]}]"))
    if not cond:
        fails.append(tc)


def store(sid, **over):
    p = SL._get_strategy_path(sid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dict(json.loads(json.dumps(SL.DEFAULT_STRATEGY_CONFIGS[sid])), **over)))
    return p


def config(route):
    if route.request.url.split("strategy_id=")[-1].split("&")[0] in DOWN or "*" in DOWN:
        route.fulfill(status=500, body="down")
    else:
        route.continue_()


def named(name, body):
    def go(route):
        if route.request.method != "GET":
            route.fulfill(json={"success": True})
        elif name in DOWN:
            route.fulfill(status=500, body="down")
        else:
            route.fulfill(json=body)
    return go


TG = {"bot_token": "test-token", "channels": [{"id": "ch1", "name": "Trades", "enabled": True, "chat_id": "-100"}]}
ACC = {"bindings": {"TMA_V2": "ANGELONE"}, "bindable": ["TMA_V2", "VET_V1"]}
PLAN = {"ok": True, "config": {"enabled": True, "members": {}}, "rows": [], "warnings": []}


def open_page(b, path="/settings", w=1440, h=900, theme="dark", admin=True):
    APP_SET.write_text(json.dumps({"theme": theme, "notify_toast": False}))
    U.LICENSE.update(ui_level="admin" if admin else "user", strategies=["*"] if admin else ["IC_V2", "TMA_V2", "TSG_V1", "VET_V1"])
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", device_scale_factor=2, has_touch=w < 768, is_mobile=w < 768)
    ctx.add_init_script("localStorage.setItem('scalp.theme', %s);" % json.dumps(theme))
    pg = ctx.new_page()
    pg.on("request", lambda r: POSTS.append((r.url.split(str(47321))[-1], r.post_data)) if r.method in ("POST", "PUT") else None)
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, entitlements={"max_lots": 10, "live_trading": True})))
    pg.route("**/api/config?*", config)
    pg.route("**/api/telegram/config", named("telegram", TG))
    pg.route("**/api/acc2/bindings", named("accounts", ACC))
    pg.route("**/api/acc2/status", lambda r: r.fulfill(json={"configured": True}))
    pg.route("**/api/live-sizer", named("sizer", PLAN))
    pg.route("**/api/app/settings", lambda r: r.fulfill(status=500, body="down") if "app" in DOWN and r.request.method == "GET" else r.continue_())
    pg.goto(f"http://preview.test:{PORT}/#{path}", wait_until="domcontentloaded")
    pg.wait_for_selector("nav a", timeout=30000)
    pg.wait_for_selector(".boot-overlay", state="detached", timeout=30000)
    pg.wait_for_timeout(500)
    return pg


def shot(pg, name, at=None):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.locator(at).first.scroll_into_view_if_needed() if at else pg.evaluate("window.scrollTo(0, 0)")
        pg.wait_for_timeout(150)
        pg.screenshot(path=os.path.join(SHOTS, f"smallfix-{name}.png"))


def pick(pg, name):
    pg.locator(f"button:has-text('{name}')").first.click()
    pg.wait_for_timeout(150)


def state(pg):
    # ── UI_SAY_IT_20261225 ── (TD-356) save = the form's own button can be pressed; it reads "Saved" / "Save changes" now (was: a button named "Save")
    return pg.evaluate("""([sel, msg]) => { const e = document.querySelector(sel); const s = document.querySelector('[data-testid=form-save]');
      return { said: !!e && e.innerText.includes(msg), said_n: document.querySelectorAll(sel).length, save: !!s && !s.disabled, modes: [...document.querySelectorAll('button')].filter(b => /^\\W*(off|paper|live|paper \\+ live)$/i.test(b.textContent.trim())).length,
               over: document.documentElement.scrollWidth - document.documentElement.clientWidth }; }""", [FAILED, MSG])


def saves():
    return [p for p in POSTS if any(x in p[0] for x in ("save_config", "app/settings", "telegram/config", "live-sizer"))]


RAIL = ["Scalp V1", "Scalp V3", "Scalp V5", "Iron Condor V1", "Iron Condor V2", "Iron Condor V4", "TMA V1", "TMA V2", "VET V1",
        "ORB V1", "EMC V1", "BRK V1", "Time Strangle", "Time Strangle V2", "BB V1", "BB V2", "Heikin Ashi"]
tma, vet = store("TMA_V2", trade_execution_mode="LIVE"), store("VET_V1", trade_execution_mode="LIVE")
raw = json.loads(tma.read_text())
raw["s1"]["main"]["lots"] = raw["s1"]["hedge"]["lots"] = 7
tma.write_text(json.dumps(raw))
kept = tma.read_text()

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])

    print("Settings, admin licence")
    DOWN.update(("*", "accounts"))
    pg = open_page(b)
    seen = {}
    for name in RAIL:
        pick(pg, name)
        seen[name] = state(pg)
    bad = {k: v for k, v in seen.items() if not v["said"] or v["said_n"] != 1 or v["save"] or v["modes"]}
    check("TC-AFIX-0041", not bad, "every strategy whose settings could not be loaded says so once, shows no form and keeps Save off", bad)
    if bad:                                                            # the old page: the rest has nothing to press
        print(f"\n{N[0] - len(fails)}/{N[0]} checks passed; the message is missing, the rest was not run")
        sys.exit(1)
    pick(pg, "TMA V2")
    shot(pg, "settings-failed-1440-dark")
    pg.click(f"{FAILED} button")
    pg.wait_for_timeout(600)
    still = state(pg)
    DOWN.clear()
    pg.click(f"{FAILED} button")
    pg.wait_for_selector(FAILED, state="detached", timeout=8000)
    s = state(pg)
    lots = pg.evaluate("[...document.querySelectorAll('input[type=number]')].map(i => i.value)")
    others = []
    for name in RAIL:
        pick(pg, name)
        others.append(state(pg))
    check("TC-AFIX-0042", still["said"] and not still["save"] and s["save"] and s["modes"] and "7" in lots and all(o["save"] and not o["said"] for o in others)
          and not saves(), "Retry keeps the message while the load still fails; once it works the stored values show, for every strategy, and nothing was saved", (still, s, lots, saves()))
    pick(pg, "TMA V2")
    shot(pg, "settings-loaded-1440-dark")
    pg.context.close()

    DOWN.add("VET_V1")
    pg = open_page(b)
    pick(pg, "ORB V1")
    orb_mode = lambda: pg.get_attribute("[data-testid=mode] [aria-pressed=true]", "data-value")   # ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) was a list; every form has the four buttons now
    before = orb_mode()
    pg.click("[data-testid=mode] [data-value=OFF]")
    pick(pg, "VET V1")
    one = state(pg)
    DOWN.clear()
    pg.click(f"{FAILED} button")
    pg.wait_for_selector(FAILED, state="detached", timeout=8000)
    pick(pg, "ORB V1")
    after = orb_mode()
    orb = SL._get_strategy_path("ORB_V1")
    pg.locator(SAVE).click()
    pg.wait_for_selector("text=✓ Saved", timeout=8000)
    check("TC-AFIX-0043", one["said"] and not one["save"] and before != "OFF" == after and json.loads(orb.read_text())["trade_execution_mode"] == "OFF",
          "one strategy fails, the others work: Retry does not touch an unsaved change in another one, and a strategy never saved before shows its defaults and can be saved", (one, before, after))
    pg.context.close()

    acc = "[data-setting=Account]"   # ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) was the row that begins with "Execution Account"
    for w, h, theme in ((1440, 900, "light"), (390, 844, "dark")):
        DOWN.add("accounts")
        pg = open_page(b, w=w, h=h, theme=theme)
        pick(pg, "TMA V2")
        s, row = state(pg), pg.inner_text(acc)
        shot(pg, f"account-failed-{w}-{theme}", at=acc)
        DOWN.clear()
        pg.locator(f"{acc} button").click()
        pg.wait_for_selector(FAILED, state="detached", timeout=8000)
        got = pg.locator(f"{acc} select").input_value()
        check("TC-AFIX-0052", MSG in row and "Account 1" not in row and s["save"] and s["over"] <= 0 and got == "ANGELONE",
              f"{w}: only the account could not be loaded: its row says so instead of showing Account 1, the settings stay usable, and Retry "
              "brings the stored account back", (s, row, got))
        pg.context.close()

    tma.write_text(kept[:-20])
    POSTS.clear()
    pg = open_page(b, theme="light")
    pick(pg, "TMA V2")
    s = state(pg)
    words = pg.inner_text(FAILED)
    shot(pg, "settings-unreadable-1440-light")
    check("TC-AFIX-0044", s["said"] and not s["save"] and "cannot be read" in words and tma.read_text() == kept[:-20] and not saves(),
          "a damaged settings file is not shown as if the defaults were stored: the page says the file cannot be read, and leaves it alone", (s, words))
    pg.context.close()
    pg = open_page(b, w=390, h=844)
    pick(pg, "TMA V2")
    s = state(pg)
    shot(pg, "settings-unreadable-390-dark")
    check("TC-AFIX-0045", s["said"] and s["over"] <= 0, "phone: the message and Retry fit the width", s)
    pg.context.close()

    print("Settings, everyone else")
    POSTS.clear()
    for w, h, theme in ((1440, 900, "dark"), (390, 844, "light")):
        pg = open_page(b, w=w, h=h, theme=theme, admin=False)
        pick(pg, "Timberwolf")
        s = state(pg)
        shot(pg, f"lots-unreadable-{w}-{theme}")
        check("TC-AFIX-0046", s["said"] and not s["save"] and not s["modes"] and s["over"] <= 0 and not saves() and tma.read_text() == kept[:-20],
              f"{w}: the lots-only page says it too, with no lots field and Save off", (s, saves()))
        if w == 1440:
            tma.write_text(kept)
            pg.click(f"{FAILED} button")
            pg.wait_for_selector(FAILED, state="detached", timeout=8000)
            pg.wait_for_selector("button:has-text('Timberwolf'):has-text('LIVE')", timeout=8000)   # the list reads every strategy again
            lots = pg.evaluate("[...document.querySelectorAll('input[type=number]')].map(i => i.value)")
            rail = pg.locator("button:has-text('Timberwolf')").first.inner_text()
            pg.locator("input[type=number]").first.fill("5")
            pg.locator(SAVE).click()
            pg.wait_for_selector("text=✓ Saved", timeout=8000)
            now = json.loads(tma.read_text())
            check("TC-AFIX-0047", "7" in lots and "LIVE" in rail.upper() and now["s1"]["main"]["lots"] == 5 and now["trade_execution_mode"] == "LIVE"
                  and set(now) >= set(json.loads(kept)), "after Retry the stored lots and mode show, in the list too, and a save works as before", (lots, rail))
            shot(pg, "lots-loaded-1440-dark")
            tma.write_text(kept[:-20])
            POSTS.clear()
        pg.context.close()
    tma.write_text(kept)
    pg = open_page(b, admin=False)
    pg.unroute("**/api/config?*")
    pg.route("**/api/config?*", lambda r: None)                        # an answer that never comes
    pick(pg, "Velvet")
    pg.locator(PAPER).first.click()
    s = state(pg)
    check("TC-AFIX-0048", not s["save"], "a change made before the stored lots have arrived cannot be saved (it would store 0 lots)", s)
    pg.context.close()

    print("The other settings pages")
    DOWN.update(("app", "telegram", "sizer"))
    POSTS.clear()
    for w, h, theme in ((1440, 900, "dark"), (390, 844, "light")):
        pg = open_page(b, w=w, h=h, theme=theme)
        pick(pg, "App Settings")
        pg.wait_for_timeout(300)
        s = state(pg)
        for i in range(3):
            pg.locator("button[role=switch]").nth(i).click()
        pg.locator("button:has-text('Kolam')").first.click(force=True)
        pg.wait_for_timeout(200)
        shot(pg, f"app-failed-{w}-{theme}")
        ok = s["said"] and not saves()
        if w == 1440:
            DOWN.discard("app")
            pg.click(f"{FAILED} button")
            pg.wait_for_selector(FAILED, state="detached", timeout=8000)
            pg.locator("button[role=switch]").nth(2).click()
            pg.wait_for_timeout(400)
            ok = ok and len(saves()) == 1 and json.loads(APP_SET.read_text())["show_account_balance"] is False
            POSTS.clear()
            DOWN.add("app")
        check("TC-AFIX-0049", ok, f"{w}: App Settings says it, and its switches save nothing until Retry has worked", (s, saves()))
        pg.context.close()
        pg = open_page(b, "/connections", w=w, h=h, theme=theme)
        pg.wait_for_timeout(500)
        said = pg.locator(FAILED).count()
        btn = pg.locator("button:has-text('Save Bot Token')").count() + pg.locator("button:has-text('Save Channel Settings')").count()
        shot(pg, f"connections-failed-{w}-{theme}", at=FAILED)
        ok = said >= 1 and btn == 0 and state(pg)["over"] <= 0
        if w == 1440:
            DOWN.discard("telegram")
            pg.locator(f"{FAILED} button").first.click()
            pg.wait_for_selector(FAILED, state="detached", timeout=8000)
            ok = ok and pg.locator("button:has-text('Edit Bot Token')").count() == 1
            DOWN.add("telegram")
        check("TC-AFIX-0050", ok and not saves(), f"{w}: Connections says it for Telegram, with no way to save an empty token or empty channels", (said, btn))
        pg.context.close()
    pg = open_page(b, "/paper-trades")
    pg.wait_for_timeout(600)
    none = pg.locator("[data-testid=ls-edit]").count()
    DOWN.clear()
    pg.reload()
    pg.wait_for_selector("[data-testid=ls-edit]", timeout=30000)
    check("TC-AFIX-0051", none == 0, "Live sizer: no Edit plan while the plan could not be loaded, and it is back once it is", none)
    pg.context.close()
    b.close()

print(f"\n{N[0] - len(fails)}/{N[0]} checks passed")
sys.exit(1 if fails else 0)
