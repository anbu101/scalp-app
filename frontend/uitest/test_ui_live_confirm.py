"""
test_ui_live_confirm.py — LIVE_CONFIRM_20261224 (TD-340): the question before LIVE or more lots.
Real browser, BUILT frontend, and the REAL settings routes (config_routes, setup_routes) on a throw-away HOME. It may
run while Scalp is open: the page is served on a port of its own, and the browser is told to send :47321 there and every
other host nowhere, so the running app is never reached.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_live_confirm.py [--shots FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import re
import socket
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
import app.api.setup_routes as SETUP                                   # noqa: E402
import app.config.strategy_loader as L                                 # noqa: E402
import app.routes.config_routes as CR                                  # noqa: E402
from app.license import license_state as LS                            # noqa: E402
from app.license.license_state import LicenseStatus                    # noqa: E402

n = len(U.app.router.routes)
U.app.include_router(CR.router)
U.app.include_router(SETUP.router)
real = [r for r in U.app.router.routes[n:] if not r.path.startswith("/api/setup/") or r.path.startswith("/api/setup/strateg")]
U.app.router.routes[:] = real + U.app.router.routes[:n]      # the settings routes answer before the quiet ones; no Setup check that goes online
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
fails, N = [], [0]
READY = {"zerodha": True, "bindings": {}, "angel": True}
SETUP_DONE = {"needed": False, "is_admin": False, "is_vps": False, "kite": {"logged_in_today": True}, "telegram": {},
              "steps": {"kite_app": True, "kite_keys": True, "kite_login": True, "strategies": False}}


def check(tc, cond, msg, detail=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + ("" if cond else f"  [{str(detail)[:500]}]"))
    if not cond:
        fails.append(tc)


def user(level, max_lots=0):
    LS.LICENSE_STATUS = LicenseStatus.VALID
    LS.ENTITLEMENTS = {"strategies": ["*"], "max_lots": max_lots, "live_trading": True, "ui_level": level}
    U.LICENSE.update(ui_level=level, strategies=["*"], entitlements=LS.ENTITLEMENTS)


def store(sid, mode, lots, **top):
    cfg = L.load_strategy_config(sid)
    cfg.update(trade_execution_mode=mode, **top)
    if "quantity" in cfg:
        cfg["quantity"]["lots"] = lots
    else:
        cfg["lots"] = lots
    L.save_strategy_config(sid, cfg)


def saved(sid="VET_V1"):
    c = L.load_strategy_config(sid)
    return c["trade_execution_mode"], (c.get("quantity") or c)["lots"]


def reply(body):
    return lambda route: route.fulfill(json=body() if callable(body) else body)


def open_page(b, path, w=1440, h=900, theme="dark", extra=()):
    SET.write_text(json.dumps({"theme": theme, "pages": {"fleet": True}}))
    pg = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", device_scale_factor=2).new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)[:300]))
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}'); localStorage.setItem('scalp_theme', '{theme}'); localStorage.setItem('scalp.settings.moreOpen', '1');")   # ── UI_ONE_LOOK_20261225 ── (TD-360) "More settings" open: Entry Cutoff stands in it
    for url, body in [("**/zerodha/status", lambda: {"configured": True, "connected": READY["zerodha"], "session_expired": not READY["zerodha"]}),
                      ("**/api/acc2/bindings", lambda: {"bindings": READY["bindings"], "sides": {}, "bindable": ["VET_V1"]}),
                      ("**/api/acc2/status", lambda: {"connected": READY["angel"], "configured": True}),
                      ("**/api/setup/status", SETUP_DONE),
                      ("**/paper_trades", {"open": [], "closed": []}),
                      ("**/system/license", lambda: dict(U.LICENSE, status="VALID", valid=True)), *extra]:
        pg.route(url, reply(body))
    pg.goto(f"http://preview.test:{PORT}/#{path}", wait_until="domcontentloaded")
    return pg


def press(pg, text):
    pg.get_by_role("button", name=re.compile(f"^{re.escape(text)}$", re.I)).first.click()


def text(pg):
    pg.wait_for_selector("[data-testid=live-confirm]", timeout=8000)
    pg.wait_for_timeout(500)
    return re.sub(r"\s+", " ", pg.locator("[data-testid=live-confirm]").inner_text())


def asked(pg, ms=900):
    pg.wait_for_timeout(ms)
    return pg.locator("[data-testid=live-confirm]").count() > 0


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, f"confirm-{name}.png"))


def fits(pg):
    return pg.evaluate("""() => { const f = document.querySelector('[data-testid=live-confirm] form'), r = f.getBoundingClientRect();
      return r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight && f.scrollWidth <= f.clientWidth
        && document.documentElement.scrollWidth <= innerWidth; }""")


def field(pg, label):
    """The input of a Settings field, by the field's name."""
    return pg.locator(f"xpath=//div[normalize-space(text())='{label}']/ancestor::div[.//input][1]//input").first


def admin_vet(b, **kw):
    pg = open_page(b, "/settings", **kw)
    pg.get_by_role("button", name=re.compile("VET")).first.click()
    pg.wait_for_timeout(500)
    return pg


# what the Fleet Monitor answers for a machine's Settings tab, from its own functions
FLEET = json.loads(subprocess.run([sys.executable, "-c", '''
import json, app_fleet as A
NOW = 1797397200.0
d = {"key": "K1", "label": "Test VPS", "support_on": 1, "last_seen": NOW - 3, "app_version": "12.0.90", "tier": "ADMIN"}
data = {"version": "12.0.90", "ui_level": "admin", "global_config": {"trade_on": False}, "mode_values": ["OFF", "PAPER", "LIVE", "PAPER_LIVE"],
        "mode_key": "trade_execution_mode", "entitlements": {"strategies": ["*"]},
        "strategies": {"VET_V1": {"trade_execution_mode": "LIVE", "quantity": {"lots": 1}, "dte_lot_mult": {"0": 0}}}}
req = {"id": "s1", "kind": "settings", "summary": "settings", "status": "done", "by": "a", "created": NOW - 60, "result_at": NOW - 55,
       "result": {"ok": True, "data": data}}
print(json.dumps({"ok": True, "signed_in": True, "username": "a", "portal": "https://portal.test", "fetched_at": NOW,
                  "data": A.support({"username": "a", "role": "admin"}, d, "settings", [], [], NOW, [d], req, None, False, "VET_V1")}))
'''], cwd=str(U.REPO / "monitor_server"), capture_output=True, text=True, check=True).stdout)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])

    print("Settings (admin)")
    user("admin")
    store("VET_V1", "PAPER", 1, dte_lot_mult={})
    CR.save_global_config({**CR.load_global_config(), "trade_on": True})
    pg = admin_vet(b)
    press(pg, "LIVE")
    field(pg, "Lots").fill("10")
    press(pg, "Save")
    t = text(pg)
    shot(pg, "settings-live-1440")
    ok = pg.locator("[data-testid=live-confirm-ok]")
    typed = pg.locator("[data-testid=live-confirm-typed]")
    check("TC-LCONF-0027", "Turn LIVE on for Velvet?" in t and "PAPER → LIVE" in t and "1 → 10 lots (65 → 650 quantity)" in t
          and "Real orders will be sent to Zerodha from the next entry." in t and "Zerodha is signed in." in t and "Trading is on." in t
          and saved() == ("PAPER", 1), "Save with LIVE on and lots 1 → 10 asks first, in plain words with the quantity, and nothing is saved yet", t)
    off = ok.is_disabled()
    typed.fill("100")
    hint = "Does not match: the new number is 10." in text(pg) and ok.is_disabled()
    typed.press("Enter")
    still = saved() == ("PAPER", 1) and asked(pg)
    check("TC-LCONF-0028", off and hint and still, "a jump of 10 times needs the new number typed; a wrong number keeps Confirm off, also for Enter", (off, hint, still))
    pg.locator("[data-testid=live-confirm-cancel]").click()
    gone = not asked(pg, 300)
    kept = field(pg, "Lots").input_value() == "10"
    press(pg, "Save")
    again = "1 → 10 lots" in text(pg)
    pg.keyboard.press("Escape")
    check("TC-LCONF-0029", gone and kept and again and not asked(pg, 300) and saved() == ("PAPER", 1),
          "Cancel and Escape leave the form as typed and save nothing; Save asks again", (gone, kept, again, saved()))
    press(pg, "Save")
    text(pg)
    typed.fill("10")
    ok.click()
    pg.wait_for_timeout(700)
    check("TC-LCONF-0030", saved() == ("LIVE", 10) and not asked(pg, 100), "the right number and Confirm save both changes", saved())

    field(pg, "Lots").fill("7")
    press(pg, "Save")
    a = asked(pg), saved()
    press(pg, "PAPER")
    field(pg, "Lots").fill("50")
    press(pg, "Save")
    c = asked(pg), saved()
    check("TC-LCONF-0031", a == (False, ("LIVE", 7)) and c == (False, ("PAPER", 50)), "fewer lots, and going to PAPER, save without a question", (a, c))

    store("VET_V1", "LIVE", 2)
    pg.context.close()
    pg = admin_vet(b)
    store("VET_V1", "PAPER", 2)      # the KILL switch set it back to PAPER while the page was open
    field(pg, "Entry Cutoff").fill("14:00")
    press(pg, "Save")
    t = text(pg)
    check("TC-LCONF-0032", "PAPER → LIVE" in t and "2 lots (130 quantity)" in t and saved() == ("PAPER", 2),
          "a page opened before KILL set the strategy to PAPER asks before it puts LIVE back", t)
    pg.locator("[data-testid=live-confirm-cancel]").click()

    READY.update(zerodha=False)
    CR.save_global_config({**CR.load_global_config(), "trade_on": False})
    press(pg, "Save")
    t = text(pg)
    shot(pg, "settings-not-ready-1440")
    pg.locator("[data-testid=live-confirm-cancel]").click()
    READY.update(bindings={"VET_V1": "ANGELONE"}, angel=True)
    press(pg, "Save")
    t2 = text(pg)
    pg.locator("[data-testid=live-confirm-cancel]").click()
    READY.update(zerodha=True, bindings={})
    check("TC-LCONF-0033", "Zerodha is signed out: log in before the market opens." in t and "Trading is paused: no new live trades until it is turned on." in t
          and "Real orders will be sent to Angel One" in t2 and "Angel One is signed in." in t2,
          "the question says when the broker login or the trading switch is off, and names the account the strategy trades on", (t, t2))
    err = list(pg.errors)
    pg.context.close()

    CR.save_global_config({**CR.load_global_config(), "trade_on": True})
    store("VET_V1", "LIVE", 10, dte_lot_mult={"0": 0})
    pg = admin_vet(b, w=390, h=844, theme="light")
    field(pg, "DTE × lots").fill("0:0, 4:1.5")
    press(pg, "Save")
    t = text(pg)
    f1 = fits(pg)
    shot(pg, "settings-dte-390-light")
    check("TC-LCONF-0034", "More LIVE lots for Velvet?" in t and "4 sessions to expiry 10 → 15 lots (650 → 975 quantity)" in t and "Type 15" in t,
          "a bigger multiplier in the days-to-expiry table of a LIVE strategy asks", t)
    err += pg.errors
    pg.context.close()

    pg = admin_vet(b)
    waiting = []
    pg.unroute("**/api/acc2/bindings")
    pg.route("**/api/acc2/bindings", lambda r: waiting.append(r))      # an account route that never answers
    field(pg, "Entry Cutoff").fill("13:45")
    press(pg, "Save")
    pg.wait_for_timeout(1500)
    check("TC-LCONF-0041", L.load_strategy_config("VET_V1")["entry_cutoff"] == "13:45" and not asked(pg, 100) and not waiting,
          "a save with nothing to ask does not wait for (or read) the account", (L.load_strategy_config("VET_V1")["entry_cutoff"], len(waiting)))
    for r in waiting:
        r.abort()
    err += pg.errors
    pg.context.close()

    print("The standard user's lots page")
    user("standard", max_lots=5)
    store("VET_V1", "LIVE", 1, dte_lot_mult={})
    pg = open_page(b, "/settings", w=390, h=844)
    pg.get_by_role("button", name=re.compile("Velvet")).first.click()
    pg.wait_for_timeout(500)
    box = pg.locator("input[type=number]").first
    box.fill("3")
    press(pg, "Save")
    t = text(pg)
    f2 = fits(pg)
    shot(pg, "lots-raise-390")
    none = saved() == ("LIVE", 1) and pg.locator("[data-testid=live-confirm-typed]").count() == 0
    pg.locator("[data-testid=live-confirm-ok]").click()
    pg.wait_for_timeout(700)
    check("TC-LCONF-0035", "More LIVE lots for Velvet?" in t and "1 → 3 lots (65 → 195 quantity)" in t and none and saved() == ("LIVE", 3),
          "1 → 3 lots on a LIVE strategy asks with one plain Confirm, then saves", (t, saved()))
    box.fill("0")
    press(pg, "Save")
    t = text(pg)
    shot(pg, "lots-zero-390")
    pg.locator("[data-testid=live-confirm-cancel]").click()
    check("TC-LCONF-0036", "Velvet: not saved" in t and "Lots must be 1 or more." in t and saved() == ("LIVE", 3) and not asked(pg, 200),
          "0 lots is refused with the reason and nothing is saved", (t, saved()))
    err += pg.errors
    pg.context.close()

    LS.ENTITLEMENTS["live_trading"] = False
    store("VET_V1", "PAPER", 1)
    pg = open_page(b, "/settings", w=390, h=844)
    pg.get_by_role("button", name=re.compile("Velvet")).first.click()
    pg.wait_for_timeout(500)
    press(pg, "LIVE")
    press(pg, "Save")
    a = asked(pg)
    check("TC-LCONF-0042", not a and saved() == ("PAPER", 1), "a licence without live trading: LIVE is saved as PAPER as before, and no question "
          "says that real orders will be sent", (a, saved()))
    err += pg.errors
    pg.context.close()
    user("standard", max_lots=5)

    print("Setup and Fleet Support")
    store("VET_V1", "PAPER", 1)
    pg = open_page(b, "/setup", w=390, h=844)
    # ── UI_ONE_LOOK_20261225 ── (TD-360) the fields carry the strategy's name now, for a standard user its code name (was: VET_V1)
    pg.get_by_label(re.compile("^(VET V1|Velvet) mode$")).select_option("LIVE", timeout=15000)
    pg.get_by_label(re.compile("^(VET V1|Velvet) lots$")).fill("5")
    pg.get_by_label(re.compile("I understand LIVE")).check()
    press(pg, "Save")
    t = text(pg)
    f3 = fits(pg)
    shot(pg, "setup-390")
    before = saved()
    pg.locator("[data-testid=live-confirm-typed]").fill("5")
    pg.locator("[data-testid=live-confirm-typed]").press("Enter")
    pg.wait_for_timeout(700)
    check("TC-LCONF-0037", "PAPER → LIVE" in t and "1 → 5 lots (65 → 325 quantity)" in t and before == ("PAPER", 1) and saved() == ("LIVE", 5),
          "Setup asks too; the number typed and Enter save it", (t, before, saved()))
    err += pg.errors
    pg.context.close()

    user("admin")
    for w, h, name in ((1440, 900, "1440"), (390, 844, "390")):
        pg = open_page(b, "/fleet?v=support&key=K1&tab=settings&s=VET_V1", w=w, h=h, extra=[("**/api/fleet-view/**", FLEET)])
        pg.wait_for_selector("[data-testid=sup-strategy]", timeout=15000)
        pg.locator("[aria-label='quantity.lots']").fill("4")
        pg.locator("[data-testid=sup-save]").click()
        t = text(pg)
        f4 = fits(pg)
        shot(pg, f"support-{name}")
        pg.locator("[data-testid=live-confirm-cancel]").click()
        no = pg.locator("[data-testid=sup-code]").count() == 0 and pg.locator("[aria-label='quantity.lots']").input_value() == "4"
        pg.locator("[data-testid=sup-save]").click()
        pg.wait_for_selector("[data-testid=live-confirm-ok]").click()
        code = pg.wait_for_selector("[data-testid=sup-code]", timeout=5000) is not None
        check("TC-LCONF-0038", "More LIVE lots for Velvet on Test VPS?" in t and "1 → 4 lots (65 → 260 quantity)" in t
              and "Trading is paused" in t and "Zerodha is" not in t and no and code and f4,
              f"{w} px: Fleet Support asks with the machine's name and its trading switch; Cancel keeps the form; Confirm goes on to the code", (t, no, code, f4))
        err += pg.errors
        pg.context.close()
    check("TC-LCONF-0039", f1 and f2 and f3 and not err, "at 390 px the question fits the screen on every page; no page error", (f1, f2, f3, err))
    b.close()

print(f"\n{N[0] - len(fails)}/{N[0]} checks passed" + (f"; FAILED: {', '.join(fails)}" if fails else ""))
sys.exit(1 if fails else 0)
# ── UI_SAY_IT_20261225 ── (TD-356) the expected words follow the app's new ones
