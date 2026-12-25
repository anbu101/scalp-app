"""
test_ui_unsaved.py — UI_SAY_IT_20261225 (TD-356, finding 5): on the Settings page nothing typed is lost without a word.
A bar names what is not saved, with Undo and Save; the list and the title show what is saved; every result of a save is shown.
Real browser, BUILT frontend, the REAL /api/config and /api/save_config on a throw-away HOME. Like test_ui_settings_load.py it
may run while Scalp is open: the page is served on a port of its own, :47321 is sent there and every other host nowhere.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_unsaved.py [--shots FOLDER] [--part admin|standard|leave|accounts|review|every]   [CHROME=/path/to/chrome]
"""
import json
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
import app.config.account_bindings as AB                               # noqa: E402
import app.config.strategy_loader as SL                                # noqa: E402
import app.routes.config_routes as CR                                  # noqa: E402

n = len(U.app.router.routes)
U.app.include_router(CR.router)
for r in reversed(U.app.router.routes[n:]):                            # before ui_server's own quiet /api/*
    U.app.router.routes.remove(r)
    U.app.router.routes.insert(0, r)
CR._ui_masked = lambda: U.LICENSE["ui_level"] != "admin"
CR.license_state.ENTITLEMENTS.update(max_lots=20, live_trading=True)
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
U.start(PORT)
from playwright.sync_api import sync_playwright                        # noqa: E402

MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = os.environ.get("CHROME") or (MAC if os.path.exists(MAC) else "/usr/bin/google-chrome")
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
PART = sys.argv[sys.argv.index("--part") + 1] if "--part" in sys.argv else None
APP_SET = U.app_settings_api.SETTINGS_FILE
APP_SET.parent.mkdir(parents=True, exist_ok=True)
NAMES = {"SCALP_V1": "Scalp V1", "SCALP_V3": "Scalp V3", "SCALP_V5": "Scalp V5", "IC_V1": "Iron Condor V1", "IC_V2": "Iron Condor V2", "IC_V4": "Iron Condor V4",
         "TMA_V1": "TMA V1", "TMA_V2": "TMA V2", "VET_V1": "VET V1", "ORB_V1": "ORB V1", "EMC_V1": "EMC V1", "BRK_V1": "BRK V1", "TSG_V1": "Time Strangle", "TSG_V2": "Time Strangle V2",
         "BB_V1": "BB V1", "BB_V2": "BB V2", "HA_V1": "Heikin Ashi"}
CODE = {"SCALP_V1": "Scala", "SCALP_V3": "Scenic", "SCALP_V5": "Scribe", "IC_V1": "Indica", "IC_V2": "Icarus", "IC_V4": "Icefield", "TSG_V1": "Tigris", "TSG_V2": "Tigris 2",
        "BB_V1": "Bobbin", "BB_V2": "Baobab", "HA_V1": "Harbor", "TMA_V1": "Tomahawk", "TMA_V2": "Timberwolf", "VET_V1": "Velvet", "ORB_V1": "Outrider", "BRK_V1": "Breaker", "EMC_V1": "Ember"}
MODE = "trade_execution_mode"
BAR, WHY, UNDO, SAVE, FORM_SAVE, DOT = (f"[data-testid={t}]" for t in ("unsaved-bar", "unsaved-why", "unsaved-undo", "unsaved-save", "form-save", "unsaved-dot"))
fails, N = [], [0]
POSTS = []                      # every form the page sent: (id, form)
SENT = []                       # every call that saves something, in order: ("form", id) or ("accounts", {id: account}, confirm)
DOWN, REFUSE = set(), {}        # ids whose settings cannot be read; ids whose save is refused, with the reason
GIVE = {}                       # {id: form}: what the page is told is saved, in place of the file
HIDDEN = []                     # ids that are switched off and idle (the "Others" group)


def check(tc, cond, msg, d=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + ("" if cond else f"  [{str(d)[:600]}]"))
    if not cond:
        fails.append(tc)


def store(**over):
    """every strategy as shipped, on PAPER; over = {"VET_V1": {"trade_execution_mode": "LIVE"}}"""
    for sid in NAMES:
        p = SL._get_strategy_path(sid)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({**json.loads(json.dumps(SL.DEFAULT_STRATEGY_CONFIGS[sid])), MODE: "PAPER", **over.get(sid, {})}))


def stored(sid):
    return json.loads(SL._get_strategy_path(sid).read_text())


def on_config(route):
    sid = route.request.url.split("strategy_id=")[-1].split("&")[0]
    if sid in DOWN:
        route.fulfill(status=500, body="down")
    elif sid in GIVE:
        route.fulfill(json={"strategy_id": sid, "config": GIVE[sid]})
    else:
        route.continue_()


def on_save(route):
    body = json.loads(route.request.post_data)
    POSTS.append((body["strategy_id"], body["config"]))
    SENT.append(("form", body["strategy_id"]))
    why = REFUSE.get(body["strategy_id"])
    route.fulfill(status=400, json={"detail": why}) if why else route.continue_()


ACCOUNTS = {}                   # the accounts as the app has them; a save replaces them all, like the real route


def on_accounts(route):
    """like app/api/acc2_routes.py (which would bring the broker code with it), with the app's own rules for one account that buys and sells"""
    if route.request.method == "POST":
        body = json.loads(route.request.post_data)
        SENT.append(("accounts", body["bindings"], body["confirm"]))
        new = sorted(set(AB.conflict_check(body["bindings"])) - set(AB.conflict_check(ACCOUNTS)))
        if new and not body["confirm"]:
            route.fulfill(json={"saved": False, "needs_confirm": True, "conflicts": new})
            return
        ACCOUNTS.clear()
        ACCOUNTS.update(body["bindings"])
    route.fulfill(json={"bindings": ACCOUNTS, "bindable": list(AB.BINDABLE_STRATEGIES)})


ACC = "select:has(option[value=ANGELONE]):visible"


def account(pg, to=None):
    """the picked account of the strategy on screen; to: pick one first"""
    pg.wait_for_selector(ACC)
    pg.wait_for_timeout(150)
    if to:
        pg.locator(ACC).select_option(to)
        pg.wait_for_timeout(150)
    return pg.locator(ACC).input_value()


def account_save(pg):
    """the account row's own button (Save, then CONFIRM)"""
    pg.locator(f"div:has(> {ACC.replace(':visible', '')}) > button:visible").click()
    pg.wait_for_timeout(300)


def open_page(b, path="/settings", w=1440, h=900, theme="dark", admin=True, strategies=None, live=True):
    APP_SET.write_text(json.dumps({"theme": theme, "notify_toast": False}))
    U.LICENSE.update(ui_level="admin" if admin else "user", strategies=strategies or ["*"])
    CR.license_state.ENTITLEMENTS["live_trading"] = live
    POSTS.clear()
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", device_scale_factor=2 if w < 768 else 1, has_touch=w < 768, is_mobile=w < 768)
    # ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) "More settings" open, so that every field can be typed in; how the fold opens by itself: test_ui_settings_words.py
    ctx.add_init_script("localStorage.setItem('scalp.theme', %s); localStorage.setItem('scalp.settings.moreOpen', '1');" % json.dumps(theme))
    pg = ctx.new_page()
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, entitlements={"max_lots": 20, "live_trading": live})))
    pg.route("**/api/config?*", on_config)
    pg.route("**/api/save_config", on_save)
    pg.route("**/api/strategies/visibility", lambda r: r.fulfill(json={"ok": True, "hidden": HIDDEN}))
    pg.route("**/api/acc2/bindings", on_accounts)
    pg.route("**/api/acc2/status", lambda r: r.fulfill(json={"configured": True}))
    pg.goto(f"http://preview.test:{PORT}/#{path}", wait_until="domcontentloaded")
    pg.wait_for_selector("nav a", timeout=30000)
    pg.wait_for_selector(".boot-overlay", state="detached", timeout=30000)
    pg.wait_for_timeout(500)
    return pg


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.wait_for_timeout(200)
        pg.screenshot(path=os.path.join(SHOTS, f"unsaved-{name}.png"))


def pick(pg, name):
    pg.locator(f"button:visible:has(:text-is('{name}')), button:visible:text-is('{name}')").first.click()
    pg.wait_for_timeout(120)


def said(pg):
    """the bar's words in one line, or None"""
    el = pg.locator(BAR)
    return " ".join(el.inner_text().split()) if el.count() else None


def button(pg):
    el = pg.locator(FORM_SAVE)
    return (el.inner_text(), el.is_enabled()) if el.count() else None


def mode(pg, label):
    # ── UI_ONE_LOOK_20261225 ── (TD-360) the same buttons on every form (ORB and EMC had a list)
    pg.locator(f"[data-testid=mode] [data-value={label.upper()}]:visible").first.click()
    pg.wait_for_timeout(80)


def field(pg, label):
    """the input beside a label of the admin form"""
    return pg.locator(f"[data-setting='{label}'] input:visible").first


def row_text(pg, name):
    return " ".join(pg.locator(f"button:has(:text-is('{name}'))").first.inner_text().split())


def dots(pg):
    """the list rows with an amber dot"""
    return pg.evaluate("(sel) => [...document.querySelectorAll('button')].filter(b => b.querySelector(sel) && b.innerText.trim()).map(b => b.innerText.trim().split('\\n')[0])", DOT)


def answer_live(pg, yes=True):
    pg.wait_for_selector("[data-testid=live-confirm]", timeout=8000)
    if not yes:
        pg.click("[data-testid=live-confirm-cancel]")
        return
    if pg.locator("[data-testid=live-confirm-typed]").count():
        pg.fill("[data-testid=live-confirm-typed]", pg.locator("[data-testid=live-confirm] label b").inner_text())
    pg.click("[data-testid=live-confirm-ok]")


def idle(pg):
    pg.wait_for_function("() => ![...document.querySelectorAll('button')].some(b => /^Saving/.test(b.textContent))", timeout=10000)
    pg.wait_for_timeout(80)


def differs(a, b, path=""):
    """the paths at which two forms differ"""
    if isinstance(a, dict) and isinstance(b, dict):
        return [x for k in {*a, *b} for x in differs(a.get(k), b.get(k), f"{path}.{k}" if path else k)]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [x for i, (p, q) in enumerate(zip(a, b)) for x in differs(p, q, f"{path}.{i}")]
    return [] if a == b else [path]


def geometry(pg, btn, name=None):   # ── UI_ONE_LOOK_20261225 ── (TD-360) the title stands before the form (data-testid settings-form) on both pages
    """where the bar stands, and what it covers at the end of the page; name: does the title run into the button"""
    g = pg.evaluate("""([bar, undo, save, btn, name]) => { const all = (s) => [...document.querySelectorAll(s)].filter(e => e.offsetParent); const q = (s) => all(s)[0].getBoundingClientRect(); const r = q(bar);
        const low = [...document.querySelectorAll('body *')].filter(e => getComputedStyle(e).position === 'fixed' && e.getBoundingClientRect().top > innerHeight / 2 && e.getBoundingClientRect().height > 0).map(e => e.getBoundingClientRect().top);
        const front = document.elementFromPoint((q(save).left + q(save).right) / 2, q(save).bottom - 3);
        const form = all('[data-testid=settings-form]')[0], head = form.previousElementSibling, leaf = (t) => [...head.querySelectorAll('*')].find(s => !s.children.length && t(s.textContent.trim())), title = name && leaf(s => s === name).getBoundingClientRect();
        const beside = [all(btn)[0], ...(name ? [leaf(s => /^(PAPER|LIVE|Off)$/.test(s))] : [])].map(e => e.getBoundingClientRect());   // the mode and the button
        const out = { bottom: r.bottom, floor: Math.min(innerHeight, ...low), high: [undo, save, btn].map(s => q(s).height), wide: document.documentElement.scrollWidth - innerWidth, inside: r.left >= 0 && r.right <= innerWidth, front: !!front && !!front.closest(save),
          over: !!title && beside.some(rr => title.right > rr.left && title.left < rr.right && title.bottom > rr.top && title.top < rr.bottom) };
        window.scrollTo(0, document.documentElement.scrollHeight); out.clear = q(bar).top - form.parentElement.getBoundingClientRect().bottom; return out; }""",
        [BAR, UNDO, SAVE, btn, name])
    pg.wait_for_timeout(100)
    return g


def launch(p):
    return p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])


def admin_page(b):
    print("Settings, admin licence")
    store()
    pg = open_page(b)
    seen, sent = {}, {}
    for sid, name in NAMES.items():
        pick(pg, name)
        seen[sid] = (button(pg), said(pg), dots(pg))
    for sid, name in NAMES.items():
        pick(pg, name)
        POSTS.clear()
        pg.click(FORM_SAVE)
        pg.wait_for_function("() => /✓ Saved/.test(document.querySelector('[data-testid=form-save]').textContent)", timeout=8000)
        first = POSTS[0][1] if len(POSTS) == 1 else None
        mode(pg, "Off")
        changed = said(pg)
        POSTS.clear()
        pg.click(SAVE)
        idle(pg)
        sent[sid] = (first, POSTS[0][1] if len(POSTS) == 1 else None, changed)
    bad = {k: v for k, v in seen.items() if v != (("Saved", True), None, [])}
    check("TC-UISET-0013", not bad, "nothing typed: no bar, no dot, and every form's own button reads Saved", bad)
    base = {sid: json.loads(json.dumps(SL.DEFAULT_STRATEGY_CONFIGS[sid])) for sid in NAMES}
    bad = {sid: (s[2], s[0] and differs({**s[0], MODE: "OFF"}, s[1] or {}), s[0] and [p for p in differs({**base[sid], MODE: "PAPER"}, s[0]) if p.split(".")[0] in base[sid]])
           for sid, s in sent.items() if not s[0] or not s[1] or differs({**s[0], MODE: "OFF"}, s[1]) or f"{NAMES[sid]}: mode PAPER → OFF" not in (s[2] or "")
           or [p for p in differs({**base[sid], MODE: "PAPER"}, s[0]) if p.split(".")[0] in base[sid]]}
    check("TC-UISET-0014", not bad, "every one of the 17 forms: Save on an untouched form sends the loaded settings, and after one change of the mode exactly that one value differs", bad)
    pg.context.close()

    store()
    pg = open_page(b)
    pick(pg, "VET V1")
    mode(pg, "Live")
    one = said(pg)
    field(pg, "Lots").fill("3")
    pg.wait_for_timeout(60)
    s = dict(bar=said(pg), one=one, btn=button(pg), dots=dots(pg), row=row_text(pg, "VET V1"), title=pg.locator("div:has(> div > [data-testid=form-save])").count(),
             head=" ".join(pg.locator(FORM_SAVE).locator("xpath=..").inner_text().split()))
    shot(pg, "admin-1440-dark")
    check("TC-UISET-0015", s["one"] == "Not saved yet. VET V1: mode PAPER → LIVE Undo Save" and s["bar"] == "Not saved yet. VET V1: mode PAPER → LIVE, lots 10 → 3 Undo Save"
          and s["btn"] == ("Save changes", True) and s["dots"] == ["VET V1"], "a change of the mode and of the lots: the bar names both at once, the list has a dot, the form's button reads Save changes", s)
    check("TC-UISET-0016", "PAPER" in s["row"] and "LIVE" not in s["row"] and "PAPER" in s["head"].upper() and "LIVE" not in s["head"].upper(),
          "the list and the title show what is saved (PAPER), not what was just picked", s)

    pick(pg, "TMA V2")
    mode(pg, "Off")
    pick(pg, "VET V1")
    kept = (field(pg, "Lots").input_value(), said(pg))
    asked = pg.locator("[role=dialog]").count()
    check("TC-UISET-0017", kept[0] == "3" and "VET V1: mode PAPER → LIVE, lots 10 → 3" in kept[1] and "TMA V2: mode PAPER → OFF" in kept[1] and not asked and not POSTS,
          "going to another strategy and back keeps what was typed, asks nothing and saves nothing", (kept, asked, POSTS))
    pg.click(UNDO)
    pg.wait_for_timeout(100)
    s = (said(pg), dots(pg), button(pg), field(pg, "Lots").input_value(), len(POSTS))
    check("TC-UISET-0018", s == (None, [], ("Saved", True), "10", 0), "Undo puts every changed form back as it was saved; the bar and the dots go, nothing is sent", s)

    table = field(pg, "DTE × lots")
    table.type("0:0, 3:1.5")
    typing = said(pg)
    table.fill("")
    back = said(pg)
    check("TC-UISET-0019", typing == "Not saved yet. VET V1: 1 setting Undo Save" and back is None,
          "a table counts while it is typed, before the field is left; emptied again there is nothing to save", (typing, back))
    pg.context.close()

    store(VET_V1={MODE: "PAPER_LIVE"})
    pg = open_page(b)
    pick(pg, "VET V1")
    pg.locator("input[aria-label^='Paper ']").first.fill("2")
    pg.wait_for_timeout(60)
    paper = said(pg)
    pg.click(SAVE)
    idle(pg)
    check("TC-UISET-0020", paper == "Not saved yet. VET V1: paper lots Undo Save" and stored("VET_V1").get("paper_lots") and "Saved: VET V1." in (said(pg) or ""),
          "the paper lots are saved with the form, so they count as a change", (paper, stored("VET_V1").get("paper_lots"), said(pg)))
    pg.context.close()

    # five changed: one is refused at the LIVE question, one by the app, one by its own form
    store()
    REFUSE["EMC_V1"] = "The settings file could not be written."
    pg = open_page(b)
    pick(pg, "VET V1")
    mode(pg, "Live")
    pick(pg, "TMA V2")
    mode(pg, "Off")
    pick(pg, "EMC V1")
    mode(pg, "Off")
    pick(pg, "Time Strangle")
    mode(pg, "Off")
    pick(pg, "HA V1" if pg.locator("button:has(:text-is('HA V1'))").count() else "Heikin Ashi")
    mode(pg, "Off")
    many = said(pg)
    shot(pg, "admin-five-1440-dark")
    check("TC-UISET-0021", many == "Not saved yet. TMA V2: mode PAPER → OFF VET V1: mode PAPER → LIVE EMC V1: mode PAPER → OFF and 2 more Undo Save",
          "several strategies: one line each for the first three, then how many more", many)
    pg.click(SAVE)
    answer_live(pg, yes=False)
    idle(pg)
    s = dict(bar=said(pg), dots=dots(pg), sent=[x[0] for x in POSTS], modes={k: stored(k)[MODE] for k in ("VET_V1", "TMA_V2", "EMC_V1", "TSG_V1", "HA_V1")})
    shot(pg, "admin-results-1440-dark")
    check("TC-UISET-0022", "Saved: TMA V2, Time Strangle, Heikin Ashi." in s["bar"] and "VET V1: mode PAPER → LIVE Not saved: you did not confirm it." in s["bar"]
          and "EMC V1: mode PAPER → OFF Not saved: The settings file could not be written." in s["bar"] and s["dots"] == ["VET V1", "EMC V1"]
          and s["sent"] == ["TMA_V2", "EMC_V1", "TSG_V1", "HA_V1"] and s["modes"] == {"VET_V1": "PAPER", "TMA_V2": "OFF", "EMC_V1": "PAPER", "TSG_V1": "OFF", "HA_V1": "OFF"},
          "Save saves them one after another: a No at the LIVE question and a refusal by the app leave those two unsaved with the reason, the others are saved and named", s)
    REFUSE.clear()
    pg.click(SAVE)
    answer_live(pg)
    idle(pg)
    s = (said(pg), dots(pg), stored("VET_V1")[MODE], stored("EMC_V1")[MODE], row_text(pg, "VET V1"))
    pg.wait_for_timeout(5600)
    check("TC-UISET-0023", s[0] == "Saved: VET V1, EMC V1." and s[1] == [] and s[2:4] == ("LIVE", "OFF") and "LIVE" in s[4] and said(pg) is None,
          "Save again with a Yes: both are saved, the list follows, and the bar says so for a moment and goes", (s, said(pg)))
    pg.context.close()

    # a form that refuses to save itself; one whose settings could not be read; one inside the closed group
    store()
    GIVE["BB_V1"] = {**stored("BB_V1"), "multiple_targets": True, "lots": 4, "lots_leg1": 1, "lots_leg2": 1}
    DOWN.add("ORB_V1")
    HIDDEN[:] = ["SCALP_V3", "BB_V2", "HA_V1"]
    pg = open_page(b)
    pick(pg, "BB V1")
    mode(pg, "Off")
    pg.click(FORM_SAVE)
    idle(pg)
    split = (said(pg), len(POSTS), button(pg), pg.locator("text=was not saved").count())
    mode(pg, "Live")
    other = said(pg)
    mode(pg, "Paper")
    typed_back = said(pg)
    mode(pg, "Off")
    check("TC-UISET-0024", "Not saved: Leg 1 (1) + Leg 2 (1) must equal total lots (4)" in split[0] and split[1] == 0 and split[2] == ("Save changes", True)
          and other == "Not saved yet. BB V1: mode PAPER → LIVE Undo Save" and typed_back is None,
          "a form that refuses itself (wrong split) says why in the bar and sends nothing; the reason goes when something in that form changes", (split, other, typed_back))
    pick(pg, "ORB V1")
    orb = (button(pg), pg.locator("[data-testid=settings-load-failed]").count(), said(pg))
    pg.click("[data-testid=settings-others]")
    pg.wait_for_timeout(400)
    pick(pg, "Heikin Ashi")
    mode(pg, "Off")
    pick(pg, "VET V1")
    pg.wait_for_timeout(300)
    if pg.locator("[data-testid=settings-others]").get_attribute("aria-expanded") == "true":
        pg.click("[data-testid=settings-others]")
        pg.wait_for_timeout(400)
    group = dots(pg)
    POSTS.clear()
    pg.click(SAVE)
    idle(pg)
    check("TC-UISET-0025", orb[0] is None and orb[1] == 1 and "ORB" not in orb[2] and "ORB_V1" not in [x[0] for x in POSTS] and SL._get_strategy_path("ORB_V1").exists(),
          "a form that could not be loaded has no Save button, is never in the bar and is never sent", (orb, [x[0] for x in POSTS]))
    check("TC-UISET-0026", group == ["BB V1", "Others"] and stored("HA_V1")[MODE] == "OFF", "a change inside the closed Others group shows as a dot on the group, and is saved with the rest", group)
    DOWN.clear()
    GIVE.clear()
    HIDDEN.clear()
    pick(pg, "App Settings")
    before = said(pg)
    sw = pg.locator("[role=switch]:visible, input[type=checkbox]:visible")
    count = sw.count()
    if count:
        sw.first.click(force=True)
        pg.wait_for_timeout(400)
    check("TC-UISET-0027", count and said(pg) == before, "App Settings saves at once: a switch there is no unsaved change", (count, before, said(pg)))
    pg.context.close()

    for w, h, theme in ((1100, 720, "light"), (390, 844, "kolam"), (375, 667, "dark")):
        store(TSG_V2={MODE: "PAPER_LIVE"})
        pg = open_page(b, w=w, h=h, theme=theme)
        pick(pg, "Time Strangle V2")                                      # the longest name with the widest mode
        mode(pg, "Paper")
        head = pg.evaluate("""(sel) => { const btn = document.querySelector(sel).getBoundingClientRect(), top = document.querySelector('[data-testid=settings-form]').previousElementSibling, pane = top.getBoundingClientRect();
            const all = [...top.querySelectorAll('*')].filter(s => !s.children.length), name = all.find(s => s.textContent === 'Time Strangle V2').getBoundingClientRect();
            const beside = [btn, ...all.filter(s => /^(PAPER|LIVE)$/.test(s.textContent)).map(s => s.getBoundingClientRect())];
            return { tags: beside.length, over: beside.some(r => name.right > r.left && name.left < r.right && name.bottom > r.top && name.top < r.bottom), left: Math.min(...beside.map(r => r.left)) - pane.left, right: pane.right - Math.max(...beside.map(r => r.right)) }; }""", FORM_SAVE)
        shot(pg, f"admin-long-{w}-{theme}")
        pg.click(UNDO)
        pick(pg, "VET V1")
        mode(pg, "Live")
        pick(pg, "TMA V2")
        mode(pg, "Off")
        shot(pg, f"admin-{w}-{theme}")
        g = geometry(pg, FORM_SAVE)
        shot(pg, f"admin-{w}-{theme}-end")
        check("TC-UISET-0029", head["tags"] == 3 and not head["over"] and head["left"] >= 0 and head["right"] >= 0, f"{w} px: the longest name, its mode and the button do not run into each other in the title", head)
        check("TC-UISET-0028", g["bottom"] <= g["floor"] and g["inside"] and g["wide"] <= 0 and g["front"] and g["clear"] >= 0 and min(g["high"]) >= (44 if w < 768 else 34),
              f"{w} px: the bar stands above the bars of the app, inside the window, big enough to press, and at the end of the page it covers nothing of the form", g)
        pg.context.close()


def path_of(form, dotted):
    for k in dotted.split("."):
        form = form[int(k)] if isinstance(form, list) else form[k]
    return form


def standard_page(b):
    print("Settings, everyone else")
    from app.config.lots_whitelist import LOTS_PATHS
    store()
    pg = open_page(b, admin=False)
    seen, sent = {}, {}
    for sid, name in CODE.items():
        pick(pg, name)
        pg.wait_for_selector(f"{FORM_SAVE}:visible", timeout=8000)
        seen[sid] = (button(pg), said(pg), dots(pg))
        mode(pg, "Off")
        words = said(pg)
        POSTS.clear()
        pg.click(SAVE)
        pg.wait_for_function("(n) => [...document.querySelectorAll('button')].some(b => b.innerText.includes(n) && /OFF$/i.test(b.innerText.trim()))", arg=name, timeout=8000)
        pg.wait_for_timeout(100)
        lots = {p: path_of(stored(sid), p) for p in LOTS_PATHS[sid]}
        sent[sid] = (words, POSTS[0][1] if len(POSTS) == 1 else None, lots)
        POSTS.clear()
    bad = {k: v for k, v in seen.items() if v[0] != ("Saved", False) or "Not saved" in (v[1] or "") or v[2]}
    check("TC-UISET-0030", not bad, "nothing typed: no bar, no dot, the form's button reads Saved and has nothing to do", bad)
    bad = {sid: s for sid, s in sent.items() if f"{CODE[sid]}: mode PAPER → OFF" not in s[0] or not s[1] or set(s[1]) - {MODE, "paper_lots"} != {p.split(".")[0] for p in s[2]}
           or s[1][MODE] != "OFF" or any(path_of(s[1], p) != v for p, v in s[2].items()) or s[1]["paper_lots"] != {p.replace(".", "/"): 0 for p in s[2]}}
    check("TC-UISET-0031", not bad, "every one of the 17 strategies: a save sends the lots, the paper lots and the mode and nothing else, and the list shows the new mode at once", bad)
    pg.context.close()

    store()
    pg = open_page(b, admin=False)
    pick(pg, "Velvet")
    lots = pg.locator("input[type=number]:visible").first
    lots.fill("50")
    capped = said(pg)
    lots.fill("3")
    mode(pg, "Live")
    s = dict(bar=said(pg), btn=button(pg), dots=dots(pg), row=row_text(pg, "Velvet"), head=" ".join(pg.locator(f"{FORM_SAVE}:visible").locator("xpath=..").inner_text().split()))
    shot(pg, "standard-1440-dark")
    check("TC-UISET-0032", s["bar"] == "Not saved yet. Velvet: mode PAPER → LIVE, lots 10 → 3 Undo Save" and s["btn"] == ("Save changes", True) and s["dots"] == ["Velvet"]
          and "PAPER" in s["row"] and "LIVE" not in s["row"] and s["head"].upper().startswith("PAPER SAVE") and "lots 10 → 20" in capped,
          "mode and lots changed: the bar names them under the code name, the list and the title still show what is saved; more lots than allowed are named as the number that will be saved", (s, capped))
    pick(pg, "Timberwolf")
    mode(pg, "Off")
    pick(pg, "Velvet")
    kept = (pg.locator("input[type=number]:visible").first.input_value(), said(pg), pg.locator("[role=dialog]").count(), len(POSTS))
    check("TC-UISET-0033", kept[0] == "3" and "Velvet: mode PAPER → LIVE, lots 10 → 3" in kept[1] and "Timberwolf: mode PAPER → OFF" in kept[1] and kept[2:] == (0, 0),
          "going to another strategy and back keeps what was typed (it was lost), asks nothing and saves nothing", kept)
    pick(pg, "Ember")                                                   # both are saved from behind another strategy
    pg.click(SAVE)
    answer_live(pg, yes=False)
    idle(pg)
    s = (said(pg), dots(pg), stored("VET_V1")[MODE], stored("TMA_V2")[MODE], row_text(pg, "Timberwolf"), [x[0] for x in POSTS])
    check("TC-UISET-0034", "Saved: Timberwolf." in s[0] and "Velvet: mode PAPER → LIVE, lots 10 → 3 Not saved: you did not confirm it." in s[0] and s[1] == ["Velvet"]
          and s[2:4] == ("PAPER", "OFF") and s[4].upper().endswith("OFF") and s[5] == ["TMA_V2"],
          "Save asks the LIVE question also for a strategy that is not on screen; a No leaves it unsaved with the reason, the other one is saved and the list follows", s)
    pg.click(SAVE)
    answer_live(pg)
    idle(pg)
    pg.wait_for_timeout(200)
    s = (said(pg), dots(pg), stored("VET_V1")[MODE], stored("VET_V1")["quantity"]["lots"], row_text(pg, "Velvet"))
    check("TC-UISET-0035", s[0] == "Saved: Velvet." and s[1] == [] and s[2:4] == ("LIVE", 3) and s[4].upper().endswith("LIVE"), "with a Yes it is saved, and the list shows LIVE at once", s)
    REFUSE["VET_V1"] = "Settings could not be loaded. Nothing has been changed."
    pick(pg, "Velvet")
    pg.wait_for_selector(f"{FORM_SAVE}:visible")
    mode(pg, "Off")
    pg.click(f"{FORM_SAVE}:visible")
    idle(pg)
    no = said(pg)
    REFUSE.clear()
    pg.click(UNDO)
    pg.wait_for_timeout(100)
    s = (said(pg), dots(pg), button(pg), stored("VET_V1")[MODE])
    check("TC-UISET-0036", "Velvet: mode LIVE → OFF Not saved: Settings could not be loaded. Nothing has been changed." in no and s == (None, [], ("Saved", False), "LIVE"),
          "a save the app refuses gives its reason; Undo puts the form back as it is saved", (no, s))

    # the accounts are posted all together: a strategy left open behind another one must not bring back an older list
    mode(pg, "Off")
    pick(pg, "Timberwolf")
    account(pg, "ANGELONE")
    account_save(pg)
    pick(pg, "Velvet")
    account(pg, "ANGELONE")
    account_save(pg)
    account_save(pg)                                                    # one buys and one sells: the second press confirms it
    check("TC-UISET-0037", ACCOUNTS.get("TMA_V2") == "ANGELONE" and ACCOUNTS.get("VET_V1") == "ANGELONE" and "Velvet: mode LIVE → OFF" in said(pg),
          "an account saved for one strategy stays when another one, with something typed, saves its own", ACCOUNTS)
    ACCOUNTS.clear()
    pg.context.close()

    # what is typed while a save is on its way
    store()
    pg = open_page(b, admin=False)
    pick(pg, "Velvet")
    pg.wait_for_selector(f"{FORM_SAVE}:visible")
    mode(pg, "Off")
    slow = {}
    pg.route("**/api/config?strategy_id=VET_V1*", lambda r: slow.setdefault("r", r))
    pg.click(SAVE)
    for _ in range(50):
        if "r" in slow:
            break
        pg.wait_for_timeout(50)
    pg.locator("input[type=number]:visible").first.fill("7")
    pg.unroute("**/api/config?strategy_id=VET_V1*")
    slow["r"].continue_()
    idle(pg)
    pg.wait_for_timeout(200)
    s = (pg.locator("input[type=number]:visible").first.input_value(), said(pg), stored("VET_V1")[MODE], stored("VET_V1")["quantity"]["lots"])
    check("TC-UISET-0039", s[0] == "7" and "Not saved yet. Velvet: lots 10 → 7" in s[1] and s[2:] == ("OFF", 10), "lots typed while a save is on its way stay on the page and count as not saved", s)
    pg.context.close()

    store()
    pg = open_page(b, admin=False, live=False)
    pick(pg, "Velvet")
    pg.wait_for_selector(f"{FORM_SAVE}:visible")
    before = pg.locator("[data-testid=no-live-licence]").count()
    mode(pg, "Live")
    note = pg.locator("[data-testid=no-live-licence]").inner_text() if pg.locator("[data-testid=no-live-licence]").count() else ""
    pg.click(SAVE)
    idle(pg)
    pg.wait_for_timeout(200)
    s = (before, note, stored("VET_V1")[MODE], pg.locator("[data-testid=no-live-licence]").count(), row_text(pg, "Velvet"))
    check("TC-UISET-0040", s[0] == 0 and "saved as PAPER" in s[1] and s[2] == "PAPER" and s[3] == 0 and "LIVE" not in s[4],
          "a licence without live trading: the page says beside the mode that LIVE will be saved as PAPER", s)
    pg.context.close()

    for w, h, theme in ((1100, 720, "light"), (390, 844, "dark"), (360, 740, "kolam")):
        store(TMA_V2={MODE: "PAPER_LIVE"})
        pg = open_page(b, w=w, h=h, theme=theme, admin=False, strategies=["IC_V2", "TMA_V2", "TSG_V1", "VET_V1"])
        pick(pg, "Timberwolf")
        pg.wait_for_selector(f"{FORM_SAVE}:visible")
        mode(pg, "Paper")
        shot(pg, f"standard-{w}-{theme}")
        g = geometry(pg, f"{FORM_SAVE}", "Timberwolf")
        shot(pg, f"standard-{w}-{theme}-end")
        check("TC-UISET-0038", g["bottom"] <= g["floor"] and g["inside"] and g["wide"] <= 0 and g["front"] and g["clear"] >= 0 and min(g["high"]) >= (44 if w < 768 else 34) and not g["over"],
              f"{w} px: the bar stands above the bars of the app, inside the window, big enough to press, covers nothing at the end of the page, and the title keeps its parts apart", g)
        pg.context.close()


ASK = "[data-testid=ask]"


def leaving(b):
    print("Leaving the page with something unsaved")
    store()
    pg = open_page(b, path="/analytics")
    dialogs, keep = [], [True]                                          # the browser's own question at closing or reloading; keep = stay
    pg.on("dialog", lambda d: (dialogs.append(d.type), d.dismiss() if keep[0] else d.accept()))
    to = lambda word: pg.locator(f"nav a:has-text('{word}')").first.click()
    where = lambda: pg.evaluate("location.hash")

    def asked():
        pg.wait_for_timeout(350)
        return " ".join(pg.locator(ASK).inner_text().split()) if pg.locator(ASK).count() else None

    def ready():
        pg.wait_for_selector(FORM_SAVE, timeout=10000)
        pg.wait_for_timeout(200)

    to("Settings")
    ready()
    to("Trades")
    free = (asked(), where())
    to("Settings")
    ready()
    pick(pg, "VET V1")
    mode(pg, "Live")
    field(pg, "Lots").fill("3")
    pg.click(UNDO)
    to("Trades")
    after_undo = (asked(), where())
    check("TC-UISET-0041", free == (None, "#/paper-trades") and after_undo == (None, "#/paper-trades"), "with nothing unsaved, also after Undo, the page is left without a question", (free, after_undo))

    to("Settings")
    ready()
    pick(pg, "VET V1")
    mode(pg, "Live")
    field(pg, "Lots").fill("3")
    to("Trades")
    q = asked()
    shot(pg, "leave-1440-dark")
    pg.click("[data-testid=ask-cancel]")
    pg.wait_for_timeout(200)
    s = (where(), field(pg, "Lots").input_value(), said(pg), len(POSTS))
    check("TC-UISET-0042", q == "Save your changes? VET V1: mode PAPER → LIVE, lots 10 → 3 Stay here Leave without saving Save" and s == ("#/settings", "3", "Not saved yet. VET V1: mode PAPER → LIVE, lots 10 → 3 Undo Save", 0),
          "a menu link asks and names what is not saved; Stay here keeps the page and everything typed", (q, s))
    to("Settings")
    s = (asked(), where(), field(pg, "Lots").input_value())
    check("TC-UISET-0043", s == (None, "#/settings", "3"), "the menu's own Settings link asks nothing and keeps what was typed", s)
    pg.evaluate("document.activeElement && document.activeElement.blur()")
    pg.keyboard.press("p")
    q = asked()
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(200)
    pg.keyboard.press("d")
    q2 = asked()
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(200)
    s = (where(), field(pg, "Lots").input_value(), pg.locator(ASK).count())
    check("TC-UISET-0044", bool(q) and bool(q2) and s == ("#/settings", "3", 0), "a key letter asks too, every time; Escape stays", (q, q2, s))

    pg.evaluate("history.back()")
    q = asked()
    at = where()
    pg.click("[data-testid=ask-cancel]")
    pg.wait_for_timeout(300)
    s = (where(), field(pg, "Lots").input_value())
    pg.evaluate("history.back()")
    q2 = asked()
    pg.click("[data-testid=ask-leave]")
    pg.wait_for_timeout(500)
    left = (where(), pg.locator(BAR).count())
    pg.evaluate("history.forward()")
    ready()
    pick(pg, "VET V1")
    back = (where(), field(pg, "Lots").input_value(), said(pg), len(POSTS), stored("VET_V1")[MODE])
    check("TC-UISET-0045", bool(q) and at == "#/settings" and s == ("#/settings", "3") and bool(q2) and left == ("#/paper-trades", 0) and back == ("#/settings", "10", None, 0, "PAPER"),
          "the browser's back asks with the page still there; Stay here stays, Leave without saving goes where back leads, and nothing was saved", (q, at, s, q2, left, back))

    mode(pg, "Live")
    pg.evaluate("location.hash = '#/connections'")
    q = asked()
    pg.click("[data-testid=ask-leave]")
    pg.wait_for_timeout(500)
    typed = (bool(q), where())
    check("TC-UISET-0046", typed == (True, "#/connections"), "an address typed by hand asks too", typed)

    to("Settings")
    ready()
    pick(pg, "VET V1")
    mode(pg, "Live")
    pick(pg, "TMA V2")
    mode(pg, "Off")
    to("Trades")
    asked()
    pg.click("[data-testid=ask-save]")
    answer_live(pg, yes=False)
    idle(pg)
    no = (where(), said(pg), stored("VET_V1")[MODE], stored("TMA_V2")[MODE])
    to("Trades")
    asked()
    pg.click("[data-testid=ask-save]")
    answer_live(pg)
    pg.wait_for_timeout(700)
    yes = (where(), stored("VET_V1")[MODE], pg.locator("[role=dialog]").count())
    check("TC-UISET-0047", no[0] == "#/settings" and "Saved: TMA V2." in no[1] and "Not saved: you did not confirm it." in no[1] and no[2:] == ("PAPER", "OFF") and yes == ("#/paper-trades", "LIVE", 0),
          "Save in the question saves with the LIVE question and then leaves; when something was not saved the page stays and says why", (no, yes))
    to("Settings")
    ready()
    to("Dashboard")
    gone = (asked(), where())
    check("TC-UISET-0048", gone == (None, "#/"), "once saved, leaving asks nothing", gone)

    to("Settings")
    ready()
    pick(pg, "VET V1")
    pg.evaluate("window.__same = 1")
    pg.reload(wait_until="domcontentloaded")
    ready()
    calm = (dialogs[:], pg.evaluate("window.__same"))
    pick(pg, "VET V1")
    mode(pg, "Paper")
    pg.evaluate("window.__same = 2")
    try:
        pg.reload(timeout=2500)
    except Exception:                                                   # held back by the question
        pass
    held = (dialogs[:], pg.evaluate("window.__same"), said(pg))
    check("TC-UISET-0049", calm == ([], None) and held[0] == ["beforeunload"] and held[1] == 2 and "mode LIVE → PAPER" in held[2],
          "closing or reloading the window: the browser asks its own question, only with something unsaved", (calm, held))
    keep[0] = False
    pg.context.close()

    for w, h, theme in ((390, 844, "light"), (375, 667, "dark")):
        store()
        pg = open_page(b, w=w, h=h, theme=theme, admin=False, strategies=["TMA_V2", "VET_V1", "IC_V2", "TSG_V1", "EMC_V1"])
        for name in ("Velvet", "Timberwolf", "Icarus", "Tigris", "Ember"):
            pick(pg, name)
            pg.wait_for_selector(f"{FORM_SAVE}:visible")
            mode(pg, "Off")
        pg.locator("nav a:has-text('Dashboard')").first.click()
        pg.wait_for_selector(ASK)
        shot(pg, f"leave-{w}-{theme}")
        g = pg.evaluate("""(sel) => { const d = document.querySelector(sel).firstElementChild, r = d.getBoundingClientRect(); return { inside: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight,
            text: d.innerText.replace(/\\s+/g, ' '), out: [...d.querySelectorAll('button')].filter(b => b.getBoundingClientRect().right > r.right || b.getBoundingClientRect().left < r.left).length, wide: document.documentElement.scrollWidth - innerWidth }; }""", ASK)
        pg.click("[data-testid=ask-save]")
        pg.wait_for_function("() => location.hash === '#/'", timeout=10000)
        modes = {k: stored(k)[MODE] for k in ("TMA_V2", "VET_V1", "IC_V2", "TSG_V1", "EMC_V1")}
        check("TC-UISET-0050", g["inside"] and not g["out"] and g["wide"] <= 0 and "Timberwolf: mode PAPER → OFF and 2 more" in g["text"] and not any(x in g["text"] for x in ("VET", "TMA")) and set(modes.values()) == {"OFF"},
              f"{w} px, a standard user: the question fits, uses the code names, and Save saves all five before it leaves", (g, modes))
        pg.context.close()


def accounts_page(b):
    print("The account of a strategy, and what is typed during a save")
    store()
    pg = open_page(b)
    pick(pg, "VET V1")
    mode(pg, "Off")
    slow = {}
    pg.route("**/api/save_config", lambda r: slow.setdefault("r", r))
    pg.click(SAVE)
    for _ in range(50):
        if "r" in slow:
            break
        pg.wait_for_timeout(50)
    field(pg, "Lots").fill("7")
    pg.unroute("**/api/save_config")
    pg.route("**/api/save_config", on_save)
    slow["r"].continue_()
    idle(pg)
    pg.wait_for_timeout(150)
    s = (field(pg, "Lots").input_value(), said(pg), stored("VET_V1")[MODE], stored("VET_V1")["quantity"]["lots"])
    check("TC-UISET-0051", s[0] == "7" and "Not saved yet. VET V1: lots 10 → 7" in s[1] and s[2:] == ("OFF", 10), "admin: lots typed while a save is on its way stay on the page and count as not saved", s)
    pg.context.close()

    store()
    ACCOUNTS.clear()
    SENT.clear()
    pg = open_page(b)
    pick(pg, "VET V1")
    account(pg, "ANGELONE")
    s = (said(pg), dots(pg), button(pg))
    shot(pg, "account-1440-dark")
    pick(pg, "TMA V2")
    other = account(pg)
    pick(pg, "VET V1")
    back = account(pg)
    pg.locator("nav a:has-text('Trades')").first.click()
    pg.wait_for_timeout(350)
    asked = " ".join(pg.locator(ASK).inner_text().split()) if pg.locator(ASK).count() else None
    pg.click("[data-testid=ask-cancel]")
    pg.wait_for_timeout(100)
    pg.click(UNDO)
    undone = (account(pg), said(pg), dots(pg), SENT[:])
    check("TC-UISET-0052", s == ("Not saved yet. VET V1: account Zerodha → Angel One Undo Save", ["VET V1"], ("Save changes", True)) and (other, back) == ("ZERODHA", "ANGELONE")
          and "VET V1: account Zerodha → Angel One" in (asked or "") and undone == ("ZERODHA", None, [], []),
          "an account that is picked and not saved: bar and dot name it, it stays when you go to another strategy and back (it was lost), leaving asks, Undo puts it back, nothing is sent", (s, other, back, asked, undone))

    account(pg, "ANGELONE")
    ACCOUNTS["ORB_V1"] = "ANGELONE"                                     # saved on another device after this page had read the accounts
    pg.click(SAVE)
    idle(pg)
    s = (account(pg), said(pg), dict(ACCOUNTS), SENT[:])
    check("TC-UISET-0053", s == ("ANGELONE", "Saved: VET V1.", {"ORB_V1": "ANGELONE", "VET_V1": "ANGELONE"}, [("accounts", {"ORB_V1": "ANGELONE", "VET_V1": "ANGELONE"}, False)]),
          "the bar's Save saves the account and nothing else, and keeps an account saved elsewhere in the meantime; the row shows the new account", s)

    pick(pg, "TMA V2")                                                  # it sells, the two on Angel One buy
    SENT.clear()
    account(pg, "ANGELONE")
    mode(pg, "Live")
    pg.click(SAVE)
    answer_live(pg)                                                     # the question comes first: nothing is sent before a yes
    idle(pg)
    pg.wait_for_timeout(200)
    no = (said(pg), pg.locator("[data-testid=live-confirm]").count(), POSTS[:], ACCOUNTS.get("TMA_V2"))
    account_save(pg)
    account_save(pg)
    row = (said(pg), ACCOUNTS.get("TMA_V2"), SENT[-1][2])
    pg.click(SAVE)
    answer_live(pg)
    idle(pg)
    pg.wait_for_timeout(150)
    s = (said(pg), stored("TMA_V2")[MODE], SENT[-1])
    check("TC-UISET-0054", "TMA V2: mode PAPER → LIVE, account Zerodha → Angel One Not saved: Angel One would then run both buying and selling strategies." in no[0] and no[1:] == (0, [], None)
          and row == ("Not saved yet. TMA V2: mode PAPER → LIVE Undo Save", "ANGELONE", True) and s == ("Saved: TMA V2.", "LIVE", ("form", "TMA_V2")),
          "an account that would buy and sell is not saved from the bar: it says why, and nothing goes LIVE; the row's own two presses save it, the reason goes, then the rest is saved", (no, row, s))
    pg.context.close()

    store()
    ACCOUNTS.clear()
    SENT.clear()
    pg = open_page(b, admin=False)
    pick(pg, "Velvet")
    pg.wait_for_selector(f"{FORM_SAVE}:visible")
    account(pg, "ANGELONE")
    mode(pg, "Live")
    pick(pg, "Ember")
    bar = said(pg)
    pg.click(SAVE)
    answer_live(pg, yes=False)
    idle(pg)
    no = (said(pg), dict(ACCOUNTS), [x[0] for x in SENT])
    pg.click(SAVE)
    answer_live(pg)
    idle(pg)
    pg.wait_for_timeout(200)
    pick(pg, "Velvet")
    s = (account(pg), stored("VET_V1")[MODE], [x[0] for x in SENT])
    check("TC-UISET-0055", bar == "Not saved yet. Velvet: mode PAPER → LIVE, account Zerodha → Angel One Undo Save" and "Velvet: mode PAPER → LIVE, account Zerodha → Angel One Not saved: you did not confirm it." in no[0]
          and no[1:] == ({}, []) and s == ("ANGELONE", "LIVE", ["accounts", "form"]),
          "a standard user: the account is named and kept the same way; Cancel at the LIVE question sends nothing, after a yes it is saved before the strategy goes LIVE, so that no order goes to the old account", (bar, no, s))
    ACCOUNTS.clear()
    pg.context.close()


def review_cases(b):
    print("Found by the review of 25 December")
    number = lambda pg: pg.locator("input[type=number]:visible").first
    store(VET_V1={MODE: "LIVE"})
    ACCOUNTS.clear()
    SENT.clear()
    pg = open_page(b)
    pick(pg, "VET V1")
    account(pg, "ANGELONE")
    field(pg, "Lots").fill("11")
    pg.click(SAVE)
    pg.wait_for_selector("[data-testid=live-confirm]", timeout=8000)
    q = " ".join(pg.locator("[data-testid=live-confirm]").inner_text().split())
    answer_live(pg, yes=False)
    idle(pg)
    no = (said(pg), dict(ACCOUNTS), SENT[:])
    field(pg, "Lots").fill("9")                                         # a form that refuses itself
    field(pg, "Opening flip guard").fill("25:99")
    pg.click(SAVE)
    idle(pg)
    refused = (said(pg), dict(ACCOUNTS), SENT[:])
    pg.click(UNDO)
    account(pg, "ANGELONE")
    field(pg, "Lots").fill("9")
    REFUSE["VET_V1"] = "the disk is full"
    pg.click(SAVE)
    idle(pg)
    late = (said(pg), dict(ACCOUNTS))
    REFUSE.clear()
    check("TC-UISET-0058", "go to Angel One" in q and "VET V1: lots 10 → 11, account Zerodha → Angel One Not saved: you did not confirm it." in no[0] and no[1:] == ({}, [])
          and "Not saved: " in refused[0] and "account Zerodha → Angel One" in refused[0] and refused[1:] == ({}, []) and "The account is saved: Angel One." in late[0] and late[1] == {"VET_V1": "ANGELONE"},
          "Cancel at the LIVE question, or a form that refuses itself, leaves the broker account untouched and still named in the bar; the question names the new account; when the form fails after the account was saved, the bar says so", (q, no, refused, late))
    ACCOUNTS.clear()
    pg.context.close()

    got = []
    for way in ("a plain link before the page", "the address of the page itself"):
        store()
        pg = open_page(b, path="/")
        pg.evaluate("""() => { const go = history.go.bind(history); window.__go = 0; history.go = (n) => { window.__go += 1; if (window.__go < 40) go(n); }; }""")
        pg.locator("nav a:has-text('Connections')").first.click()
        pg.wait_for_timeout(300)
        if way.startswith("a plain"):
            pg.evaluate("location.hash = '#/analytics'")                # as the "Setup guide" link and the end of Setup do
            pg.wait_for_timeout(300)
            pg.locator("nav a:has-text('Settings')").first.click()
            to = "#/analytics"
        else:
            pg.evaluate("location.hash = '#/settings'")
            to = "#/connections"
        pg.wait_for_selector(FORM_SAVE, timeout=10000)
        pg.wait_for_timeout(200)
        pick(pg, "VET V1")
        field(pg, "Lots").fill("3")
        for end in ("ask-cancel", "ask-leave"):
            pg.evaluate("history.back()")
            pg.wait_for_timeout(700)
            asked = pg.locator(ASK).count()
            at = pg.evaluate("location.hash")
            if asked:
                pg.click(f"[data-testid={end}]")
                pg.wait_for_timeout(400)
            got.append((way, end, asked, at, pg.evaluate("location.hash") == ("#/settings" if end == "ask-cancel" else to), pg.evaluate("window.__go ?? 99") <= 2))   # 99: the page was loaded anew, what was typed is gone
        pg.context.close()
    check("TC-UISET-0059", len(got) == 4 and all(g[2:] == (1, "#/settings", True, True) for g in got),
          "Back after a plain link or a typed address asks once with Settings still there, stays or goes back one page, and never jumps to and fro", got)

    store()
    GIVE["VET_V1"] = {"quantity": {"lots": 25}, MODE: "PAPER"}          # saved before the licence's limit became 20
    pg = open_page(b, admin=False)
    pick(pg, "Velvet")
    pg.wait_for_selector(f"{FORM_SAVE}:visible")
    calm = (said(pg), button(pg))
    number(pg).fill("20")
    down = (said(pg), button(pg))
    pg.click(SAVE)
    GIVE.clear()
    idle(pg)
    pg.wait_for_timeout(300)
    at_limit = (said(pg), button(pg)[1], stored("VET_V1")["quantity"]["lots"])
    number(pg).fill("28")
    over = (said(pg), button(pg), pg.locator("[data-testid=over-limit]").inner_text() if pg.locator("[data-testid=over-limit]").count() else None)
    shot(pg, "standard-over-limit")
    pg.click(SAVE)
    idle(pg)
    pg.wait_for_timeout(300)
    done = (number(pg).input_value(), button(pg)[1], POSTS[-1][1]["quantity"]["lots"], [x for x in (said(pg),) if "Not saved" in (x or "")])
    check("TC-UISET-0060", calm == (None, ("Saved", False)) and "lots 25 → 20" in (down[0] or "") and down[1] == ("Save changes", True) and at_limit == ("Saved: Velvet.", False, 20)
          and "lots 20 → 28" in (over[0] or "") and over[1] == ("Save changes", True) and "20 will be saved" in (over[2] or "") and done == ("20", False, 20, []),
          "a standard user at the licence's limit: more lots than allowed never read Saved, the page says that the limit will be saved and then shows it; a saved number above the limit is calm until it is changed, and can be brought down", (calm, down, at_limit, over, done))
    pg.context.close()

    store(VET_V1={MODE: "LIVE"})
    pg = open_page(b, admin=False)
    pick(pg, "Velvet")
    pg.wait_for_selector(f"{FORM_SAVE}:visible")
    pg.wait_for_timeout(200)
    head = lambda: " ".join(pg.locator(f"{FORM_SAVE}:visible").locator("xpath=..").inner_text().split()).upper()
    looked = lambda: (pg.evaluate("window.dispatchEvent(new Event('focus'))"), pg.wait_for_timeout(400))
    was = head()
    store()                                                             # KILL on the phone
    looked()
    now = (head(), row_text(pg, "Velvet"), said(pg))
    mode(pg, "Live")
    again = (said(pg), button(pg))
    number(pg).fill("4")
    store(VET_V1={MODE: "OFF"})
    looked()
    kept = (said(pg), number(pg).input_value())
    check("TC-UISET-0061", was.startswith("LIVE") and now[0].startswith("PAPER") and "LIVE" not in now[1] and now[2] is None and "Velvet: mode PAPER → LIVE" in (again[0] or "") and again[1] == ("Save changes", True)
          and "mode PAPER → LIVE, lots 10 → 4" in (kept[0] or "") and kept[1] == "4",
          "a standard user: a mode that was changed elsewhere is read when the window is looked at again, and can be set again; what is typed is never replaced", (was, now, again, kept))
    pg.context.close()


# every control of the form on screen, without its Save button and the account row
CONTROLS = """() => { const form = [...document.querySelectorAll('[data-testid=settings-form]')].find(e => e.offsetParent);
  window.__c = [...form.querySelectorAll('input, select, button')].filter(e => e.offsetParent && !e.disabled && !e.closest('[data-setting=Account]'));
  return window.__c.map(e => ({ tag: e.tagName, type: e.type, label: e.getAttribute('aria-label') || '', value: e.value, checked: !!e.checked, text: e.textContent.trim().slice(0, 30), look: e.tagName === 'BUTTON' ? getComputedStyle(e).backgroundColor + getComputedStyle(e).color : '',
    max: e.max, step: e.step, hint: e.placeholder || '', options: e.tagName === 'SELECT' ? [...e.options].filter(o => !o.disabled).map(o => o.value) : [] })); }"""


def another(c):
    """another value for a control, or None"""
    v = c["value"]
    if c["tag"] == "SELECT":
        return c["options"][(c["options"].index(v) + 1) % len(c["options"])] if v in c["options"] and len(c["options"]) > 1 else None
    if c["type"] == "number":
        up = float(v or 0) + float(c["step"] or 1)
        up = float(v) - float(c["step"] or 1) if c["max"] and up > float(c["max"]) else up
        return f"{up:g}"
    if c["type"] == "time":
        return "10:17" if v != "10:17" else "10:18"
    if "4+" in c["hint"]:
        return "0:-1, 4+:-2"
    if "0:0" in c["hint"]:
        return "0:0, 3:1.5"
    return f"{v[:3]}{(int(v[3:]) + 5) % 60:02d}" if len(v) == 5 and v[2] == ":" else None


def every_control(b):
    print("Every single control")
    for who, names, tc in (("admin", NAMES, "TC-UISET-0056"), ("a standard user", CODE, "TC-UISET-0057")):
        bad, n, skipped = [], 0, []
        for start in ("PAPER", "PAPER_LIVE"):
            store(**{sid: {MODE: start} for sid in NAMES})
            pg = open_page(b, w=1500, h=1000, admin=who == "admin")
            pg.add_style_tag(content="* { transition: none !important; animation: none !important; }")   # the colour of a button tells which one is on
            for sid, name in names.items():
                pick(pg, name)
                pg.wait_for_selector(f"{FORM_SAVE}:visible", timeout=8000)
                was = pg.evaluate(CONTROLS)
                for i, c in enumerate(was):
                    if start == "PAPER_LIVE" and not c["label"].startswith("Paper "):
                        continue                                        # the paper lots are only shown then; the rest was done
                    el, to = pg.evaluate_handle(f"() => window.__c[{i}]").as_element(), None
                    if c["tag"] == "BUTTON" or c["type"] in ("checkbox", "radio"):
                        el.click()
                    else:
                        to = another(c)
                        if to is None:
                            skipped.append((sid, c["label"] or c["value"]))
                            continue
                        el.select_option(to) if c["tag"] == "SELECT" else el.fill(to)
                    pg.wait_for_timeout(30)
                    now, bar = pg.evaluate(CONTROLS), said(pg) or ""
                    n += 1
                    if (now != was) != (f"{name}: " in bar):
                        bad.append((sid, i, c["type"], c["text"], c["value"], to, "changed" if now != was else "same", bar))
                    if bar:
                        pg.click(UNDO)
                        pg.wait_for_timeout(30)
                    if pg.evaluate(CONTROLS) != was or said(pg):
                        bad.append((sid, i, c["type"], c["text"], c["value"], to, "not put back", said(pg)))
                        was = pg.evaluate(CONTROLS)
            pg.context.close()
        check(tc, not bad and not skipped and n > 100 and not POSTS, f"{who}: each of the {n} controls of the 17 forms is changed once: the bar comes exactly when something changed, and Undo puts it back as it was", (len(bad), skipped, bad[:8]))


with sync_playwright() as p:
    b = launch(p)
    if PART in (None, "admin"):
        admin_page(b)
    if PART in (None, "standard"):
        standard_page(b)
    if PART in (None, "leave"):
        leaving(b)
    if PART in (None, "accounts"):
        accounts_page(b)
    if PART in (None, "review"):
        review_cases(b)
    if PART in (None, "every"):
        every_control(b)
    b.close()
print(f"\n{N[0] - len(fails)}/{N[0]} checks passed" + (f"; FAILED: {', '.join(fails)}" if fails else ""))
sys.exit(1 if fails else 0)
