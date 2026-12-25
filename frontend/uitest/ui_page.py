"""
ui_page.py — UI_SAY_IT_20261225 (TD-356): one page of the app with its own made-up brokers, for the browser suites of the UI
packages (test_ui_say_it.py, test_ui_fit.py). BUILT frontend, the REAL /api/global_config on a throw-away HOME; the brokers are
answered here. Like test_ui_car.py it serves the page on a port of its own, so a suite may run while Scalp is open.
Every suite takes [--shots FOLDER] [--only part,part]   [CHROME=/path/to/chrome]
"""
import json
import os
import re
import socket
import sys
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
from calm_fixture import INDICES, MARKET, METERS                       # noqa: E402
from dash_fixture import FLEET                                         # noqa: E402
import app.routes.config_routes as CR                                  # noqa: E402

U.app.router.routes[0:0] = [r for r in CR.router.routes if r.path == "/api/global_config"]   # before the "quiet answer" catch-all
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
U.start(PORT)
from playwright.sync_api import sync_playwright                        # noqa: E402

MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = os.environ.get("CHROME") or (MAC if os.path.exists(MAC) else "/usr/bin/google-chrome")
arg = lambda name: sys.argv[sys.argv.index(name) + 1] if name in sys.argv else None
SHOTS, ONLY = arg("--shots"), arg("--only")
SET = U.app_settings_api.SETTINGS_FILE
SET.parent.mkdir(parents=True, exist_ok=True)
WIDE, PHONE = (1440, 900), (390, 844)
fails, N = [], [0]
LINES = "[data-testid=off-notices] [data-off]"
OVER = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
ROWS = {"open": [], "closed": [{"tradingsymbol": "NIFTY26NOV25500CE", "pnl": 1200}], "accounts": {"zerodha": {"ok": True}}}
NO_ROWS = {"open": [], "closed": [], "totals": {"realised": 0, "unrealised": 0, "total": 0}, "accounts": {"zerodha": {"ok": False}}}
SETUP_DONE = {"needed": False, "is_admin": False, "is_vps": False, "kite": {"logged_in_today": True, "api_key_hint": "ab…yz"}, "telegram": {},
              "steps": {"kite_app": True, "kite_keys": True, "kite_login": True, "strategies": True}}
STRATEGIES = {"ok": True, "max_lots": 999, "live_allowed": True, "strategies": [{"id": "VET_V1", "mode": "PAPER", "lots": 1}, {"id": "IC_V2", "mode": "OFF", "lots": 1}]}


def check(tc, cond, msg, detail=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + ("" if cond else f"\n        -> {str(detail)[:600]}"), flush=True)
    if not cond:
        fails.append(tc)


def switch(on=None):
    """The real Trading switch, as the backend keeps it."""
    if on is not None:
        CR.save_global_config({**CR.load_global_config(), "trade_on": on})
    return CR.load_global_config()["trade_on"]


def meters(route):
    ids = [s for s in unquote(route.request.url.split("strategies=")[-1].split("&")[0]).split(",") if s]
    route.fulfill(json={"ok": True, "meters": {s: METERS[s] for s in ids if s in METERS}, "errors": {}})


class Page:
    """One page with its own brokers: change `zerodha`, `angel`, `positions` or `fleet` and the next poll sees it."""

    def __init__(self, b, size=WIDE, path="/", clock="13:05", layout="modern", theme="dark", level="admin", trading=True, answers=None, **state):
        switch(trading)
        self.zerodha, self.angel, self.positions, self.fleet = True, None, ROWS, FLEET
        self.login_url, self.angel_answer = {"login_url": "https://kite.zerodha.test/login"}, {"connected": True}
        self.trading_day = True
        self.__dict__.update(state)
        self.posts, self.popups = [], []
        SET.write_text(json.dumps({"dashboard_layout": layout, "theme": theme}))
        U.LICENSE.update(ui_level=level, strategies=["*"] if level == "admin" else ["IC_V2", "TMA_V2", "TSG_V1", "VET_V1"])
        phone = size[0] < 700
        ctx = b.new_context(viewport={"width": size[0], "height": size[1]}, timezone_id="Asia/Kolkata", device_scale_factor=2, has_touch=phone, is_mobile=phone)
        pg = self.pg = ctx.new_page()
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)[:300]))
        pg.on("dialog", lambda d: (self.popups.append(d.message), d.dismiss()))      # the Mac app shows none of these
        pg.on("request", lambda r: self.posts.append((r.url.split(":47321", 1)[-1], r.post_data)) if r.method == "POST" else None)
        pg.clock.install(time=f"2026-11-17T{clock}:00+05:30")          # it runs on by itself; tick() jumps to the next poll
        pg.add_init_script(f"localStorage.setItem('scalp.strategyHost.focusId','TMA_V2'); localStorage.setItem('scalp.theme','{theme}'); localStorage.setItem('scalp_theme','{theme}');"
                           "window.OPENED = []; window.open = (u) => { window.OPENED.push(u); return window.BLOCK ? null : window; };")
        ok = lambda f: lambda r: self.answer(r, f())
        for url, f in {"**/status": lambda: {"backend": "UP", "engine": "RUNNING", "market": "OPEN", "mode": "LIVE", "trading_day": self.trading_day},
                       "**/zerodha/status": lambda: {"configured": self.zerodha is not None, "connected": self.zerodha is True, "session_expired": self.zerodha is False, "login_at": "2026-11-17T08:41:00+05:30"},
                       "**/zerodha/funds": lambda: {"net": 100000} if self.zerodha else {"connected": False},
                       "**/zerodha/login-url": lambda: self.login_url,
                       "**/api/acc2/status": lambda: {"configured": self.angel is not None, "connected": self.angel is True, "enabled": True, "client_code": "A000001"},
                       "**/api/acc2/funds": lambda: {"available": 50000} if self.angel else {},
                       "**/api/acc2/force-login": lambda: self.angel_answer,
                       "**/positions/today*": lambda: self.positions, "**/api/fleet/today": lambda: self.fleet,
                       "**/api/fleet/indices": lambda: INDICES, "**/market_indices": lambda: MARKET, "**/paper_trades": lambda: {"open": [], "closed": []},
                       "**/api/guard/status": lambda: {"ok": True, "stopped": False, "text": "", "job": None, "closing": False, "limits": {}, "fired": []},
                       "**/api/setup/status": lambda: SETUP_DONE, "**/api/setup/strategies": lambda: STRATEGIES, "**/api/setup/complete": lambda: {"ok": True},
                       "**/system/license": lambda: dict(U.LICENSE, status="VALID", valid=True), **(answers or {})}.items():
            pg.route(url, ok(f))
        pg.route("**/api/replay/meters*", meters)
        pg.route("**/api/replay/find*", lambda r: r.fulfill(status=404, json={"detail": "no trade"}))
        pg.goto(f"http://preview.test:{PORT}/#{path}", wait_until="domcontentloaded")
        pg.wait_for_selector("nav a", timeout=60000)
        pg.wait_for_timeout(500)
        self.tick(1600)                                                # the switch says "paused" only after a second look

    def tick(self, ms=5100, wait=500):
        """The next poll, without waiting for it."""
        self.pg.clock.fast_forward(ms)
        self.pg.wait_for_timeout(wait)

    @staticmethod
    def answer(route, body):
        if isinstance(body, tuple):
            route.fulfill(status=body[0], json=body[1])
        else:
            route.fulfill(json=body)

    def text(self, sel):
        loc = self.pg.locator(sel)
        return re.sub(r"\s+", " ", loc.first.inner_text()).strip() if loc.count() else None

    def lines(self):
        return [(e.get_attribute("data-off"), e.get_attribute("data-notice"), re.sub(r"\s+", " ", e.inner_text()).strip()) for e in self.pg.locator(LINES).all()]

    def press(self, name, wait=700):
        self.pg.get_by_role("button", name=name, exact=True).first.click()
        self.pg.wait_for_timeout(wait)

    def head(self):
        """The header's word and its colour (desktop). With one account the balance stands there, and the word only when something is off."""
        e = self.pg.locator("[data-testid=nav-state]").first
        return re.sub(r"₹[\d,]+", "", e.inner_text()).strip().upper(), e.get_attribute("data-tone")

    def body(self):
        return re.sub(r"\s+", " ", self.pg.inner_text("body"))

    def shot(self, name):
        if SHOTS:
            os.makedirs(SHOTS, exist_ok=True)
            self.pg.screenshot(path=os.path.join(SHOTS, f"{os.path.basename(sys.argv[0])[8:-3]}-{name}.png"))

    def close(self):
        """No page error, nothing in a browser pop-up, not wider than its window."""
        over = self.pg.evaluate(OVER)
        if over:                                                       # just made narrower on a busy computer: what counts is what stays
            self.pg.wait_for_timeout(1000)
            over = self.pg.evaluate(OVER)
        bad = (self.pg.errors, self.popups, over)
        self.pg.context.close()
        return bad == ([], [], 0) or bad


def run(*parts):
    """Every part of a suite (or the ones named with --only) in one browser, then the count."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
            f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        for part in parts:
            if not ONLY or part.__name__ in ONLY.split(","):
                part(browser)
        browser.close()
    print(f"\n{N[0] - len(fails)} of {N[0]} checks passed" + (f"; FAILED: {sorted(set(fails))}" if fails else ""))
    sys.exit(1 if fails else 0)
