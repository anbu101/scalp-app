#!/usr/bin/env python3
# apply_car_screen.py — fence CAR_SCREEN_20261223 (TD-327, DEF-240)
# 23 Dec 2026: Scalp opened on the car display (CarPlay, through the DashTV app) gets about 280 x 240 points. Two fixed
# bars took a third of that, tab names ran into each other, titles ran under the bell, and today's MTM needed a scroll.
#   1. hooks/useCarScreen.js (new): a screen at most 480 wide and 300 tall is a car display. The page is zoomed out to 360
#      points across, because a point there is over twice the size of a phone's.
#   2. App.jsx: one slim bottom bar (tab icons + today's total) in place of the P&L strip and the tab bar; bell in the corner.
#   3. CalmDashboard.jsx, CalmHero.jsx: a tighter top, so MTM, Live / Paper and closed / open / from high show at once.
#   4. index.css, NotificationCenter.jsx: page titles, the start-up card and the alert list fit the screen.
#   5. fleetKit.jsx (DEF-240): on a phone too, the bell no longer sits on the Fleet page's Sign out button.
# Phones, tablets and computers keep their layout (only the Fleet header moves, 40 points, on phones).
# Tests: frontend/uitest/test_ui_car.py TC-CAR-0001..0013 (needs a built frontend, so it is not run here);
# the frontend's phone, Fleet and standard-view suites run here.
# Run: python3 apply_car_screen.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "CAR_SCREEN_20261223"
PARENTS = {"frontend/src/App.jsx": "FLEET_SOUNDS_20261217",
           "frontend/src/pages/CalmDashboard.jsx": "DASH_TIDY_20261126",
           "frontend/src/components/calm/CalmHero.jsx": "FLEET_HERO_20261218",
           "frontend/src/components/NotificationCenter.jsx": "THEME_PHASE2A_20260831",
           "frontend/src/pages/fleetKit.jsx": "FLEET_SOUNDS_20261217",
           "frontend/src/index.css": "FLEET_FEED_SCROLL_20261218"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_car_screen.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["frontend/scripts/test_phone_fit.mjs", "frontend/scripts/test_fleet_page.mjs", "frontend/scripts/test_fleet_views.mjs",
         "frontend/scripts/test_fleet_sounds.mjs", "frontend/scripts/test_standard_view.mjs"]
EDITS = {
 'frontend/src/App.jsx': [
  ('import { useIsMobile }  from "./hooks/useIsMobile";\n',
   'import { useIsMobile }  from "./hooks/useIsMobile";\nimport { useCarScreen, useCarPage } from "./hooks/useCarScreen";   // ── CAR_SCREEN_20261223 ──\n'),
  ('function BottomTabBar({ health }) {\n',
   "function BottomTabBar({ health, car = false }) {   // ── CAR_SCREEN_20261223 ── car: one slim bar, icons + today's total\n"),
  ('  const location = useLocation();\n',
   '  const location = useLocation();\n  const { positions } = useMarketData();\n'),
  ('  ];\n',
   '  ];\n  if (car) {\n    const total = positions?.totals?.total ?? 0;\n    return (\n      <nav data-testid="car-bar" style={{ position: "fixed", bottom: 0, left: 0, right: 0, zIndex: 200, display: "flex", height: 42,\n        background: colors.bg.secondary, borderTop: `1px solid ${colors.border.light}` }}>\n        {tabs.map((tab) => {\n          const isActive = location.pathname === tab.path;\n          return (\n            <Link key={tab.path} to={tab.path} title={tab.label} aria-label={tab.label} style={{ flex: 1, minWidth: 0, display: "flex", alignItems: "center",\n              justifyContent: "center", textDecoration: "none", fontSize: 20, lineHeight: 1, background: isActive ? `${dotColor}10` : "transparent",\n              borderTop: `2px solid ${isActive ? dotColor : "transparent"}` }}>{tab.icon}</Link>\n          );\n        })}\n        <span data-testid="car-total" title="Today\'s P&L" style={{ display: "flex", alignItems: "center", padding: "0 10px", borderLeft: `1px solid ${colors.border.dark}`,\n          fontFamily: "monospace", fontWeight: 800, fontSize: 14, whiteSpace: "nowrap", color: total === 0 ? colors.text.muted : total > 0 ? colors.success : colors.danger }}>\n          {total >= 0 ? "+" : "−"}₹{Math.round(Math.abs(total)).toLocaleString("en-IN")}\n        </span>\n      </nav>\n    );\n  }\n'),
  ('function MobileNotificationBell() {\n',
   'function MobileNotificationBell() {\n  const car = useCarScreen();   // ── CAR_SCREEN_20261223 ── car: up in the corner\n'),
  ('      top: "calc(8px + env(safe-area-inset-top))",\n      right: 10,\n',
   '      top: car ? 0 : "calc(8px + env(safe-area-inset-top))",\n      right: car ? 4 : 10,\n'),
  ('  const isMobile = useIsMobile();\n',
   '  const isMobile = useIsMobile();\n  const car = useCarScreen();   // ── CAR_SCREEN_20261223 ──\n  useCarPage(car);\n'),
  ('                {isMobile && <MobilePnLStrip />}\n                {isMobile && <BottomTabBar health={health} />}\n',
   '                {isMobile && !car && <MobilePnLStrip />}   {/* ── CAR_SCREEN_20261223 ── */}\n                {isMobile && <BottomTabBar health={health} car={car} />}\n'),
  ('              padding-bottom: ${isMobile ? "104px" : "30px"};\n',
   '              padding-bottom: ${car ? "50px" : isMobile ? "104px" : "30px"};\n'),
 ],
 'frontend/src/pages/CalmDashboard.jsx': [
  ('import { useIsMobile } from "../hooks/useIsMobile";\n',
   'import { useIsMobile } from "../hooks/useIsMobile";\nimport { useCarScreen } from "../hooks/useCarScreen";   // ── CAR_SCREEN_20261223 ──\n'),
  ('  const isMobile = useIsMobile();\n',
   '  const isMobile = useIsMobile();\n  const car = useCarScreen();   // ── CAR_SCREEN_20261223 ── the page is only ~300 px tall: tighter top, no weekday\n'),
  ('    <div data-testid="calm-dateline" style={{ display: "flex", alignItems: "center", gap: SP.sm, flexWrap: "wrap", ...T.meta, fontSize: 13, color: C.muted, paddingRight: isMobile ? SP.xxl + SP.sm : 0 }}>\n      <span>{dateStr} · {clockNow()} · {sessionText(nowMin)}</span>\n      {periodLinks}\n',
   '    <div data-testid="calm-dateline" style={{ display: "flex", alignItems: "center", gap: car ? `${SP.xs}px ${SP.sm}px` : SP.sm, flexWrap: "wrap", ...T.meta, fontSize: car ? 12 : 13, color: C.muted, paddingRight: isMobile ? SP.xxl + SP.sm : 0 }}>\n      <span>{car ? "" : `${dateStr} · `}{clockNow()} · {sessionText(nowMin)}</span>\n      {!car && periodLinks}\n'),
  ('        {!loaded ? "· loading" : feedStale ? (error ? "· feed error, showing last good data" : `· feed stale ${feedAge}s`) : ""}\n      </span>\n',
   '        {!loaded ? "· loading" : feedStale ? (error ? "· feed error, showing last good data" : `· feed stale ${feedAge}s`) : ""}\n      </span>\n      {car && periodLinks}   {/* ── CAR_SCREEN_20261223 ── time and broker share the first line */}\n'),
  ('    <div data-calm-root data-testid="calm-root" style={{ padding: isMobile ? `${SP.lg}px ${SP.lg}px ${SP.xxl}px` : `${SP.xl}px ${SP.xxl}px ${SP.xxxl}px`,\n',
   '    <div data-calm-root data-testid="calm-root" style={{ padding: car ? `${SP.sm}px ${SP.md}px ${SP.lg}px` : isMobile ? `${SP.lg}px ${SP.lg}px ${SP.xxl}px` : `${SP.xl}px ${SP.xxl}px ${SP.xxxl}px`,\n'),
  ('      <div style={{ maxWidth: 3200 /* WIDE_SCREEN2_20261118: was 2000; a 32-inch (2560 px) fills, a 4K TV at 1x keeps readable lines */, margin: "0 auto",   /* WIDE_SCREEN_20261117: was 1360 — left 184 px empty on each side of a 16-inch MacBook Pro */ display: "flex", flexDirection: "column", gap: isMobile ? SP.xl : SP.xxxl }}>\n',
   '      <div style={{ maxWidth: 3200 /* WIDE_SCREEN2_20261118: was 2000; a 32-inch (2560 px) fills, a 4K TV at 1x keeps readable lines */, margin: "0 auto",   /* WIDE_SCREEN_20261117: was 1360 — left 184 px empty on each side of a 16-inch MacBook Pro */ display: "flex", flexDirection: "column", gap: car ? SP.md : isMobile ? SP.xl : SP.xxxl }}>\n'),
  ('        <CalmHero totals={data?.totals} paths={data?.paths} nowMin={nowMin} armed={idle.length} carried={carried} compact={isMobile} dateLine={dateLine} market={market}\n',
   '        <CalmHero totals={data?.totals} paths={data?.paths} nowMin={nowMin} armed={idle.length} carried={carried} compact={isMobile} car={car} dateLine={dateLine} market={market}\n'),
  ('          <div style={{ display: "flex", alignItems: "baseline", gap: SP.md, flexWrap: "wrap", marginBottom: SP.lg }}>\n',
   '          <div style={{ display: "flex", alignItems: "baseline", gap: SP.md, flexWrap: "wrap", marginBottom: car ? SP.sm : SP.lg }}>\n'),
 ],
 'frontend/src/components/calm/CalmHero.jsx': [
  ('function HeroSplit({ t, both, compact }) {\n  const size = compact ? 15 : 17;\n',
   'function HeroSplit({ t, both, compact, car = false }) {   // ── CAR_SCREEN_20261223 ── car: smaller, so the three figures share a line\n  const size = car ? 13 : compact ? 15 : 17;\n'),
  ('      {both && <span style={{ ...T.meta, color: C.muted }}>Live and Paper are never added together.</span>}\n',
   '      {both && !car && <span style={{ ...T.meta, color: C.muted }}>Live and Paper are never added together.</span>}\n'),
  ('export default function CalmHero({ totals, paths, nowMin, armed = 0, carried = 0, compact = false, dateLine, market = null, aside = null }) {   // ── READY_PANEL_20261118 ── aside\n',
   'export default function CalmHero({ totals, paths, nowMin, armed = 0, carried = 0, compact = false, car = false, dateLine, market = null, aside = null }) {   // ── CAR_SCREEN_20261223 ── car: compact, and tighter still\n    // ── READY_PANEL_20261118 ── aside\n'),
  ('      <section aria-label="Today" data-testid="calm-hero" data-book="none" style={{ display: "flex", flexDirection: compact ? "column" : "row", flexWrap: "wrap", alignItems: "flex-start", gap: compact ? SP.lg : SP.xxxl }}>\n        <div style={{ flex: compact ? "1 1 auto" : "1 1 460px", minWidth: 0, display: "flex", flexDirection: "column", gap: SP.lg }}>   {/* ── READY_PANEL_20261118 ── left column; the panel sits beside it */}\n',
   '      <section aria-label="Today" data-testid="calm-hero" data-book="none" style={{ display: "flex", flexDirection: compact ? "column" : "row", flexWrap: "wrap", alignItems: "flex-start", gap: car ? SP.sm : compact ? SP.lg : SP.xxxl }}>\n        <div style={{ flex: compact ? "1 1 auto" : "1 1 460px", minWidth: 0, display: "flex", flexDirection: "column", gap: car ? SP.sm : SP.lg }}>   {/* ── READY_PANEL_20261118 ── left column; the panel sits beside it */}\n'),
  ('    <div ref={leftRef} style={{ alignSelf: compact ? undefined : "flex-start", flex: compact ? "1 1 auto" : "1 1 460px", minWidth: compact ? 0 : 300, maxWidth: compact ? undefined : 620, display: "flex", flexDirection: "column", gap: compact ? SP.md : SP.lg }}>\n',
   '    <div ref={leftRef} style={{ alignSelf: compact ? undefined : "flex-start", flex: compact ? "1 1 auto" : "1 1 460px", minWidth: compact ? 0 : 300, maxWidth: compact ? undefined : 620, display: "flex", flexDirection: "column", gap: car ? SP.sm : compact ? SP.md : SP.lg }}>\n'),
  ('              style={{ flex: 1, minHeight: 44, textAlign: "left", font: "inherit", cursor: "pointer", borderRadius: RADIUS.inner, padding: `${SP.sm}px ${SP.md}px`,\n',
   '              style={{ flex: 1, minHeight: car ? 34 : 44, textAlign: "left", font: "inherit", cursor: "pointer", borderRadius: RADIUS.inner, padding: car ? `${SP.xs}px ${SP.md}px` : `${SP.sm}px ${SP.md}px`,\n                ...(car ? { display: "flex", alignItems: "center", justifyContent: "space-between", gap: SP.sm } : null),   /* ── CAR_SCREEN_20261223 ── name and figure on one line */\n'),
  ('      {period === "today" ? <HeroSplit t={t} both={both} compact={compact} />   /* ── HERO_SPLIT_20261120 ── */\n',
   '      {period === "today" ? <HeroSplit t={t} both={both} compact={compact} car={car} />   /* ── HERO_SPLIT_20261120 ── */\n'),
 ],
 'frontend/src/components/NotificationCenter.jsx': [
  ('      {open && (\n        <div\n',
   '      {open && (\n        <div data-testid="bell-panel"   /* ── CAR_SCREEN_20261223 ── sized for a car display in index.css */\n'),
  ('          <div style={{ maxHeight: 420, overflowY: "auto" }}>\n',
   '          <div data-testid="bell-list" style={{ maxHeight: 420, overflowY: "auto" }}>\n'),
 ],
 'frontend/src/pages/fleetKit.jsx': [
  ('        marginBottom: spacing.sm }}>\n',
   '        marginBottom: spacing.sm, paddingRight: isMobile ? 40 : 0 /* ── CAR_SCREEN_20261223 ── (DEF-240) the bell sat on Sign out */ }}>\n'),
 ],
 'frontend/src/index.css': [
  ('.fleet-feed-scroll:hover::-webkit-scrollbar-thumb { background: rgba(127, 127, 127, 0.45) !important; }\n',
   '.fleet-feed-scroll:hover::-webkit-scrollbar-thumb { background: rgba(127, 127, 127, 0.45) !important; }\n\n/* ── CAR_SCREEN_20261223 ── a car display (hooks/useCarScreen.js): page titles on one line, clear of the bell */\n:root[data-car] h1 { font-size: 18px !important; line-height: 24px !important; margin-top: 0 !important; padding-right: 44px; }\n/* the 520 px start-up card and the 380 px alert list, made to fit */\n:root[data-car] .boot-overlay > div:last-child { zoom: 0.66; }\n:root[data-car] [data-testid="bell-panel"] { max-width: 340px !important; }\n:root[data-car] [data-testid="bell-list"] { max-height: 155px !important; }\n'),
 ],
 'frontend/uitest/README.md': [
  ('    PYTHONPATH=../backend python3 uitest/test_ui_debug_menu.py  # 6 checks: no pill on any Dashboard layout; admin Settings has it; user Settings does not\n',
   '    PYTHONPATH=../backend python3 uitest/test_ui_debug_menu.py  # 6 checks: no pill on any Dashboard layout; admin Settings has it; user Settings does not\n\n## Car display, about 280 x 240 points (CAR_SCREEN_20261223)\n\n    PYTHONPATH=../backend python3 uitest/test_ui_car.py         # 35 checks; its own port, so it may run while Scalp is open\n'),
 ],
}
NEW = {
 'frontend/src/hooks/useCarScreen.js': '// frontend/src/hooks/useCarScreen.js — ── CAR_SCREEN_20261223 ──\n// A car display (CarPlay through a browser app such as DashTV) gives the page about 280 × 240 points\n// (measured on Anbu\'s Baleno, 23 Dec 2026; the whole CarPlay screen is 400 × 240). No phone or tablet\n// is that short, so size alone decides: at most 480 wide AND at most 300 tall.\n//\n// What the app does there (App.jsx, CalmDashboard, CalmHero, index.css [data-car]):\n//   · the page is zoomed out to phone density (360 px across), because a point on a car display is over\n//     twice the size of a point on a phone\n//   · one slim bottom bar (tab icons + today\'s total) replaces the P&L strip and the tab bar\n//   · the Dashboard\'s top is tightened, so the big number shows without scrolling\nimport { useEffect, useLayoutEffect, useState } from "react";\n\nexport const CAR_MAX_W = 480, CAR_MAX_H = 300, CAR_LAYOUT_W = 360;\n\nexport const isCarSize = (w, h) => w > 0 && h > 0 && w <= CAR_MAX_W && h <= CAR_MAX_H;\nexport const carZoom = (w) => Math.max(0.7, Math.min(1, w / CAR_LAYOUT_W));\n\nconst typing = () => /^(input|textarea|select)$/i.test(document.activeElement?.tagName || "");\n\nexport function useCarScreen() {\n  const [car, setCar] = useState(() => isCarSize(window.innerWidth, window.innerHeight));\n  useEffect(() => {\n    const h = () => {\n      const now = isCarSize(window.innerWidth, window.innerHeight);\n      // an Android keyboard shortens the window while a field has the focus: that is not a car\n      if (now && typing()) return;\n      setCar(now);\n    };\n    window.addEventListener("resize", h);\n    return () => window.removeEventListener("resize", h);\n  }, []);\n  return car;\n}\n\n/* App.jsx only: puts the zoom and the data-car mark on <html>, and takes both away again */\nexport function useCarPage(car) {\n  useLayoutEffect(() => {\n    const el = document.documentElement;\n    if (!car) return undefined;\n    const fit = () => { el.style.zoom = String(carZoom(window.innerWidth)); };\n    el.setAttribute("data-car", "1");\n    fit();\n    window.addEventListener("resize", fit);\n    return () => { window.removeEventListener("resize", fit); el.removeAttribute("data-car"); el.style.zoom = ""; };\n  }, [car]);\n}\n',
 'frontend/uitest/test_ui_car.py': '"""\ntest_ui_car.py — CAR_SCREEN_20261223: Scalp on a car display (CarPlay, about 280 x 240 points).\nReal browser, BUILT frontend, canned Dashboard scenes. Unlike the other UI suites it may run while\nScalp is open: the page is served on a port of its own, and the browser is told to send :47321 there\nand every other host nowhere, so the running app is never reached.\n\n    cd frontend && CI=false npm run build\n    PYTHONPATH=../backend python3 uitest/test_ui_car.py [--shots FOLDER]   [CHROME=/path/to/chrome]\n"""\nimport json\nimport os\nimport socket\nimport sys\nfrom urllib.parse import unquote\n\nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\nimport ui_server as U                                                  # noqa: E402\nfrom calm_fixture import INDICES, MARKET, METERS                       # noqa: E402\nfrom dash_fixture import FLEET                                         # noqa: E402\n\nwith socket.socket() as _s:\n    _s.bind(("127.0.0.1", 0))\n    PORT = _s.getsockname()[1]\nU.start(PORT)\nfrom playwright.sync_api import sync_playwright                        # noqa: E402\n\nMAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"\nCHROME = os.environ.get("CHROME") or (MAC if os.path.exists(MAC) else "/usr/bin/google-chrome")\nSHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None\nSET = U.app_settings_api.SETTINGS_FILE\nSET.parent.mkdir(parents=True, exist_ok=True)\nSET.write_text(json.dumps({"dashboard_layout": "modern", "theme": "arcade", "pages": {"fleet": True}}))\nU.LICENSE.update(ui_level="admin", strategies=["*"])\nPOS = {"open": [], "closed": [{"tradingsymbol": "NIFTY26NOV25500CE", "pnl": 138353}]}\nPAGES = ["/", "/analytics", "/paper-trades", "/settings", "/connections", "/fleet"]\nfails, N = [], [0]\n\n\ndef check(tc, cond, msg):\n    N[0] += 1\n    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}")\n    if not cond:\n        fails.append(tc)\n\n\ndef meters(route):\n    ids = [s for s in unquote(route.request.url.split("strategies=")[-1].split("&")[0]).split(",") if s]\n    route.fulfill(json={"ok": True, "meters": {s: METERS[s] for s in ids if s in METERS}, "errors": {}})\n\n\ndef reply(body):\n    return lambda route: route.fulfill(json=body)\n\n\ndef open_page(b, w, h, path="/", touch=True):\n    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", device_scale_factor=2, has_touch=touch, is_mobile=touch)\n    pg = ctx.new_page()\n    pg.clock.set_fixed_time("2026-11-17T13:05:00+05:30")\n    pg.add_init_script("localStorage.setItem(\'scalp.strategyHost.focusId\',\'TMA_V2\');")\n    for url, body in (("**/api/fleet/today", FLEET), ("**/api/fleet/indices", INDICES), ("**/market_indices", MARKET), ("**/positions/today*", POS),\n                      ("**/paper_trades", {"open": [], "closed": []}),   # an error here makes the page retry without a pause\n                      ("**/system/license", dict(U.LICENSE, status="VALID", valid=True))):\n        pg.route(url, reply(body))\n    pg.route("**/api/replay/meters*", meters)\n    pg.route("**/api/replay/find*", lambda r: r.fulfill(status=404, json={"detail": "no trade"}))\n    pg.goto(f"http://preview.test:{PORT}/#{path}", wait_until="domcontentloaded")\n    return pg\n\n\nBOX = "s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"\nCLASH = """() => { const bell = document.querySelector(\'button[title=Notifications]\'); if (!bell) return \'no bell\'; const b = bell.getBoundingClientRect();\n  const hit = q => q.left < b.right - 1 && q.right > b.left + 1 && q.top < b.bottom - 1 && q.bottom > b.top + 1;\n  return [...document.querySelectorAll(\'#root h1, #root button, #root a, #root select\')].filter(e => { if (e === bell) return false;\n    if (e.tagName !== \'H1\') return hit(e.getBoundingClientRect()); const r = document.createRange(); r.selectNodeContents(e); return [...r.getClientRects()].some(hit);\n  }).map(e => e.textContent.trim().slice(0, 30)).join(\', \'); }"""\nSTATE = """() => ({ car: document.documentElement.hasAttribute(\'data-car\'), zoom: document.documentElement.style.zoom,\n  bar: !!document.querySelector(\'[data-testid=car-bar]\'), labels: document.body.innerText.includes(\'Connect\') && [...document.querySelectorAll(\'nav a\')].some(a => a.innerText.includes(\'Analytics\')),\n  over: document.documentElement.scrollWidth - document.documentElement.clientWidth })"""\n\n\ndef shot(pg, name):\n    if SHOTS:\n        os.makedirs(SHOTS, exist_ok=True)\n        pg.screenshot(path=os.path.join(SHOTS, name + ".png"))\n\n\ndef ready(pg, ms=700):\n    pg.wait_for_selector("nav a", timeout=30000)\n    pg.wait_for_timeout(ms)\n\n\nwith sync_playwright() as p:\n    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",\n        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])\n\n    print("The car display")\n    for w, h, pg in [(w, h, open_page(b, w, h)) for w, h in ((280, 240), (340, 240), (400, 240))]:\n        pg.wait_for_selector("[data-testid=calm-hero-figure]", timeout=30000)\n        ready(pg)\n        bar, fig, split = (pg.evaluate(BOX, s) for s in ("[data-testid=car-bar]", "[data-testid=calm-hero-figure]", "[data-testid=calm-hero-split]"))\n        shot(pg, f"dash-{w}x{h}")\n        check("TC-CAR-0001", bool(bar) and abs(bar[3] - h) < 1.5 and abs(bar[2] - w) < 1.5 and bar[3] - bar[1] <= 45,\n              f"{w}x{h}: one bar along the bottom, at most 45 points tall")\n        if not bar:\n            pg.context.close()\n            continue\n        check("TC-CAR-0002", bool(bar and fig and split) and fig[1] >= 0 and split[3] <= bar[1],\n              f"{w}x{h}: the big number and its closed / open / from-high line show without scrolling")\n        tabs = pg.evaluate("[...document.querySelectorAll(\'[data-testid=car-bar] a\')].map(a => { const r = a.getBoundingClientRect(); return [r.left, r.right, a.getAttribute(\'aria-label\'), a.scrollWidth > a.clientWidth]; })")\n        total = pg.evaluate("(() => { const e = document.querySelector(\'[data-testid=car-total]\'); const r = e.getBoundingClientRect(); return [e.innerText, r.left, r.right]; })()")\n        check("TC-CAR-0003", len(tabs) == 6 and all(t[1] - t[0] >= 28 and t[2] and not t[3] for t in tabs)\n              and all(tabs[i][1] <= tabs[i + 1][0] + 0.5 for i in range(5)) and tabs[-1][1] <= total[1] + 0.5 and total[2] <= w + 0.5,\n              f"{w}x{h}: six tabs, 28 points wide or more, none over another or over the total")\n        check("TC-CAR-0004", total[0].strip() == "+₹1,38,353", f"{w}x{h}: the bar shows today\'s total ({total[0].strip()})")\n        pg.context.close()\n\n    for x in PAGES:\n        pg = open_page(b, 280, 240, x)\n        ready(pg)\n        shot(pg, "page-" + (x.strip("/") or "dashboard"))\n        s = pg.evaluate(STATE)\n        clash = pg.evaluate(CLASH)\n        check("TC-CAR-0005", s["car"] and s["bar"] and s["over"] <= 0, f"{x}: car layout, nothing wider than the screen")\n        check("TC-CAR-0006", clash == "", f"{x}: the title and the buttons are clear of the bell" + (f" (under it: {clash})" if clash else ""))\n        if x != PAGES[-1]:\n            pg.context.close()\n    if fails:\n        print(f"\\n{N[0] - len(fails)}/{N[0]} checks passed; the car layout is missing or broken, the rest was not run")\n        sys.exit(1)\n    pg.tap("button[title=Notifications]")\n    pg.wait_for_timeout(300)\n    box, bar = pg.evaluate(BOX, "[data-testid=bell-panel]"), pg.evaluate(BOX, "[data-testid=car-bar]")\n    shot(pg, "alerts")\n    check("TC-CAR-0011", bool(box) and box[0] >= 0 and box[2] <= 280 and box[3] <= bar[1], "the alert list opens inside the screen, above the bar")\n    pg.tap("button[title=Notifications]")\n    pg.tap("[data-testid=car-bar] a[aria-label=Settings]")\n    pg.wait_for_timeout(700)\n    check("TC-CAR-0007", pg.evaluate("location.hash") == "#/settings", "a tap on a tab icon opens its page")\n\n    q = open_page(b, 280, 240)\n    q.wait_for_selector(".boot-overlay", timeout=30000)\n    box = q.evaluate(BOX, ".boot-overlay > div:last-child")\n    shot(q, "start-up")\n    check("TC-CAR-0012", bool(box) and box[0] >= 0 and box[1] >= 0 and box[2] <= 280 and box[3] <= 240, "the start-up card fits the screen")\n    q.context.close()\n\n    print("Everything else stays as it was")\n    pg.set_viewport_size({"width": 414, "height": 700})\n    pg.wait_for_timeout(500)\n    s = pg.evaluate(STATE)\n    back = not s["car"] and not s["bar"] and s["zoom"] == "" and s["labels"]\n    pg.set_viewport_size({"width": 280, "height": 240})\n    pg.wait_for_timeout(500)\n    s = pg.evaluate(STATE)\n    check("TC-CAR-0008", back and s["car"] and s["bar"], "moved to the phone it is the phone layout, back in the car the car layout, with no reload")\n    for w, h, t in ((390, 844, True), (320, 480, True), (667, 290, True), (1440, 900, False), (420, 700, False)):\n        q = open_page(b, w, h, touch=t)\n        ready(q)\n        s = q.evaluate(STATE)\n        check("TC-CAR-0009", not s["car"] and not s["bar"] and s["zoom"] == "", f"{w}x{h} is not a car: no zoom, no car bar")\n        q.context.close()\n    q = open_page(b, 390, 844, "/fleet")\n    ready(q)\n    check("TC-CAR-0013", q.evaluate(CLASH) == "", "phone, Fleet page: Sign out is clear of the bell (DEF-240)")\n    q.context.close()\n    q = open_page(b, 390, 700, "/connections")\n    ready(q)\n    q.evaluate("(() => { const i = document.createElement(\'input\'); document.body.appendChild(i); i.focus({ preventScroll: true }); })()")\n    q.set_viewport_size({"width": 390, "height": 290})\n    q.wait_for_timeout(500)\n    check("TC-CAR-0010", not q.evaluate(STATE)["car"], "a phone whose keyboard shortens the window keeps the phone layout")\n    b.close()\n\nprint(f"\\n{N[0] - len(fails)}/{N[0]} checks passed")\nsys.exit(1 if fails else 0)\n',
}
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def repo_map():
    for gen, a_ in (("scripts/gen_repo_map.py", []), ("scripts/regression/master_suite.py", ["refresh"])):
        g = os.path.join(repo, gen)
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {gen} {' '.join(a_)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", os.path.relpath(bak, repo))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel, body in NEW.items():
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", os.path.relpath(p, repo)); continue
            os.remove(p); n += 1
            d = os.path.dirname(p)
            if os.path.isdir(os.path.join(d, "__pycache__")) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = rd(p)
        if applied(cur, rel): print("  already applied:", os.path.relpath(p, repo)); continue
        if FENCE in cur: die(f"{os.path.relpath(p, repo)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done, made = [], []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for d in reversed(made):
        shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
        if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map()
try:
    for p, cur, new in plan:
        d = os.path.dirname(p)
        if not os.path.isdir(d): os.makedirs(d); made.append(d)
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="car_screen_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied. Scalp has a layout for the car display. Build the frontend, then commit the changed files and this script.")
