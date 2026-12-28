"""
test_ui_settings_words.py — UI_ONE_LOOK_20261225 (TD-360, finding 22): the Settings page in plain words.
Mode, account and lots on top; what rarely changes in a fold that opens by itself when it needs you; nothing too wide or too small.
Real browser, BUILT frontend, the REAL /api/config and /api/save_config on a throw-away HOME; served on a port of its own (like
test_ui_unsaved.py), so it may run while Scalp is open. That every field kept its limits: scripts/test_settings_fields.py.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_settings_words.py [--shots FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import re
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
CR.license_state.ENTITLEMENTS.update(max_lots=20, live_trading=True)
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
IDS = ("SCALP_V1", "SCALP_V3", "SCALP_V5", "IC_V1", "IC_V2", "IC_V4", "TMA_V1", "TMA_V2", "VET_V1", "ORB_V1", "EMC_V1", "BRK_V1", "TSG_V1", "TSG_V2", "BB_V1", "BB_V2", "HA_V1", "BB_V3", "SNX_V1")   # ── BB3_PAPER_20261226 ── ── SNX_V1_20261228 ──
CODE = ("Scala", "Scenic", "Scribe", "Indica", "Icarus", "Icefield", "Tomahawk", "Timberwolf", "Velvet", "Outrider", "Ember", "Breaker", "Tigris", "Tigris 2", "Bobbin", "Baobab", "Harbor", "Beacon", "Sphinx")
FOLD, SAVE = "[data-testid=more-settings]", "[data-testid=form-save]:visible"
NEVER = re.compile(r"\b(config|sealed|parity|fail(s|ed)? (closed|open)|ships off|naked|MTM|EOD|basket)\b|>|[\u2600-\u27bf\U0001f300-\U0001faff]", re.I)   # words of the workshop, emoji
OK_SIGNS = str.maketrans("", "", "✓⚠")
fails, N = [], [0]
POSTS = []


def check(tc, cond, msg, d=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + ("" if cond else f"  [{str(d)[:700]}]"))
    if not cond:
        fails.append(tc)


def store(mode="PAPER"):
    for sid in IDS:
        p = SL._get_strategy_path(sid)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({**json.loads(json.dumps(SL.DEFAULT_STRATEGY_CONFIGS[sid])), "trade_execution_mode": mode}))


def open_page(b, w=1440, h=900, theme="dark", admin=True):
    APP_SET.write_text(json.dumps({"theme": theme, "notify_toast": False}))
    U.LICENSE.update(ui_level="admin" if admin else "user", strategies=["*"])
    POSTS.clear()
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", device_scale_factor=2 if w < 768 else 1, has_touch=w < 768, is_mobile=w < 768)
    ctx.add_init_script("localStorage.setItem('scalp.theme', %s);" % json.dumps(theme))
    pg = ctx.new_page()
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, entitlements={"max_lots": 20, "live_trading": True})))
    pg.route("**/api/strategies/visibility", lambda r: r.fulfill(json={"ok": True, "hidden": []}))
    pg.route("**/api/acc2/bindings", lambda r: r.fulfill(json={"bindings": {}, "bindable": list(IDS)}))
    pg.route("**/api/acc2/status", lambda r: r.fulfill(json={"configured": True}))
    pg.on("request", lambda r: POSTS.append(json.loads(r.post_data)) if r.method == "POST" and r.url.endswith("/api/save_config") else None)
    pg.goto(f"http://preview.test:{PORT}/#/settings", wait_until="domcontentloaded")
    pg.wait_for_selector("nav a", timeout=30000)
    pg.wait_for_selector(".boot-overlay", state="detached", timeout=30000)
    pg.wait_for_selector(SAVE, timeout=30000)
    pg.wait_for_timeout(400)
    return pg


def pick(pg, sid):
    pg.locator(f"[data-strategy={sid}]:visible").first.click()
    pg.wait_for_timeout(150)


def is_open(pg):
    return pg.locator(FOLD).evaluate("e => e.open")


def shut(pg, yes=True):
    """close (or open) the fold as a person does"""
    if is_open(pg) == yes:
        pg.locator(f"{FOLD} > summary").click()
        pg.wait_for_timeout(100)


def saved(pg):
    pg.wait_for_function("() => ![...document.querySelectorAll('button')].some(b => /^Saving/.test(b.textContent))", timeout=10000)
    pg.wait_for_timeout(150)


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.wait_for_timeout(200)
        pg.screenshot(path=os.path.join(SHOTS, f"words-{name}.png"), full_page=True)


# what is wrong with the look: wider than the window, a text that is too small, a button too low for a finger, a control that sticks out of its card
LOOK = """(phone) => { const out = [], form = [...document.querySelectorAll('[data-testid=settings-form]')].find(e => e.offsetParent), box = form.getBoundingClientRect();
  if (document.documentElement.scrollWidth > innerWidth) out.push('page ' + document.documentElement.scrollWidth + ' > ' + innerWidth);
  const walk = document.createTreeWalker(form.parentElement, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) { const t = walk.currentNode, e = t.parentElement; if (!t.textContent.trim() || !e.offsetParent) continue;
    const px = parseFloat(getComputedStyle(e).fontSize); if (px < 11) out.push(px + 'px: ' + t.textContent.trim().slice(0, 40)); }
  for (const e of form.querySelectorAll('input, select, button')) { if (!e.offsetParent) continue; const r = e.getBoundingClientRect(), tag = (e.closest('[data-setting]')?.dataset.setting || e.closest('[data-grid]')?.dataset.grid || '') + ' ' + e.tagName;
    if (!e.closest('[data-grid]') && (r.right > box.right + 1 || r.left < box.left - 1)) out.push('sticks out: ' + tag);
    if (phone && e.type !== 'checkbox' && e.type !== 'radio' && r.height < 43.5) out.push('low ' + r.height + ': ' + tag); }
  return out; }"""


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
    print("What is on top, what is folded")
    store()
    pg = open_page(b)
    bad = {}
    for sid in IDS:
        pick(pg, sid)
        top = pg.evaluate("""() => { const f = [...document.querySelectorAll('[data-testid=settings-form]')].find(e => e.offsetParent), d = f.querySelector('details');
          const up = [...f.querySelectorAll('[data-setting], [data-grid]')].filter(e => !d || !d.contains(e)).map(e => e.dataset.setting || 'grid:' + e.dataset.grid);
          return { up, open: d ? d.open : null, said: d ? d.querySelector('summary').innerText.replace(/[▸▾]/g, '').replace(/\\s+/g, ' ').trim() : '', inside: d ? d.querySelectorAll('[data-setting]').length : 0 }; }""")
        want = f"More settings {top['inside']} settings" if top["inside"] > 1 else None
        if top["up"][:1] != ["Mode"] or "Account" not in top["up"][:3] or not any(re.search("lots", x, re.I) or x == "grid:legs" for x in top["up"]) \
                or top["open"] or (want and top["said"] != want):
            bad[sid] = top
    check("TC-UISET-0062", not bad, "every one of the 19 forms: mode, account and lots stand on top, the rest is in a closed fold that says how many settings it holds", bad)
    pg.context.close()

    print("The fold opens by itself")
    pg = open_page(b)
    pick(pg, "VET_V1")
    start = is_open(pg)
    shut(pg, False)                                                     # opened by hand
    kept = pg.evaluate("localStorage.getItem('scalp.settings.moreOpen')")
    pick(pg, "TMA_V2")
    same = is_open(pg)
    shut(pg)
    pick(pg, "VET_V1")
    again = is_open(pg)
    check("TC-UISET-0063", (start, kept, same, again) == (False, "1", True, False), "open or closed is one choice for every strategy, and the device remembers it", (start, kept, same, again))

    shut(pg, False)
    cut = pg.locator("[data-setting='Entry Cutoff'] input")
    cut.fill("14:05")
    cut.blur()
    shut(pg)                                                            # closed over an unsaved change: a dot on it
    dot = pg.locator(f"{FOLD} > summary [data-testid=unsaved-dot]").count()
    pick(pg, "TMA_V2")
    other = is_open(pg)
    pick(pg, "VET_V1")
    back = is_open(pg)
    shot(pg, "fold-unsaved-1440-dark")
    pg.click("[data-testid=unsaved-undo]")
    pg.wait_for_timeout(100)
    check("TC-UISET-0064", (dot, other, back, cut.input_value() != "14:05") == (1, False, True, True),
          "something not saved in the fold: a dot on the closed fold, and it is open when you come back to the strategy; Undo works as before", (dot, other, back, cut.input_value()))

    guard = pg.locator("[data-setting='Opening flip guard'] input[type=text], [data-setting='Opening flip guard'] input[type=time], [data-setting='Opening flip guard'] input:not([type])").first
    guard.fill("25:99")
    guard.blur()
    shut(pg)
    pg.locator(SAVE).click()                                            # the form refuses itself: nothing is sent, the reason stands in the fold
    pg.wait_for_timeout(300)
    own = (is_open(pg), len(POSTS), pg.locator("[data-testid=unsaved-why]").count())
    pg.click("[data-testid=unsaved-undo]")
    shut(pg)
    pg.route("**/api/save_config", lambda r: r.fulfill(status=400, json={"detail": "The settings file could not be written."}))
    pg.locator("[data-testid=mode] [data-value=OFF]:visible").first.click()
    before = is_open(pg)
    pg.locator(SAVE).click()
    saved(pg)
    app = (before, is_open(pg), len(POSTS), pg.locator("[data-testid=unsaved-why]").count())
    check("TC-UISET-0065", own == (True, 0, 1) and app == (False, True, 1, 1), "a save that the form or the app refuses opens the fold, and the bar says why", (own, app))
    pg.context.close()

    print("Words and sizes")
    for w, h, theme in ((1440, 900, "light"), (1100, 800, "dark"), (390, 844, "kolam")):
        pg = open_page(b, w=w, h=h, theme=theme)
        shut(pg, False)
        look, words = {}, {}
        for sid in IDS:
            pick(pg, sid)
            got = pg.evaluate(LOOK, w < 768)
            text = pg.locator("[data-testid=settings-form]:visible").inner_text().translate(OK_SIGNS)
            hit = sorted({m.group(0) for m in NEVER.finditer(text)})
            look.update({sid: got} if got else {})
            words.update({sid: hit} if hit else {})
        shot(pg, f"harbor-{w}-{theme}")
        check("TC-UISET-0066", not look and not words, f"{w} px, {theme}: with the fold open nothing is wider than the window, no text is below 11 px, "
              + ("every control is 44 px high, " if w < 768 else "") + "and no word of the workshop stands on the page", (look, words))
        pg.context.close()
    bad = {}
    for w, h in ((1440, 900), (390, 844)):
        pg = open_page(b, w=w, h=h, admin=False)
        for sid, name in zip(IDS, CODE):
            pick(pg, sid)
            got = pg.evaluate(LOOK, w < 768)
            text = pg.locator("[data-testid=settings-form]:visible").inner_text()
            named = re.findall(r"\b[A-Z]{2,5}[ _]V\d|Iron Condor|Strangle|Heikin", text)
            if got or named or NEVER.search(text.translate(OK_SIGNS)) or pg.locator(FOLD).count():
                bad[f"{name} {w}"] = (got, named, NEVER.findall(text.translate(OK_SIGNS)))
        shot(pg, f"standard-{w}-dark")
        pg.context.close()
    check("TC-UISET-0069", not bad, "a standard user: the same rows for each of the 19, by code name only, nothing too wide, too small or folded", bad)
    b.close()

print(f"\n{N[0] - len(fails)}/{N[0]} checks passed" + (f"; FAILED: {', '.join(fails)}" if fails else ""))
sys.exit(1 if fails else 0)
