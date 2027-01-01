"""
test_ui_standard_view.py — UI_SAY_IT_20261225 (TD-356, finding 7): what a licence that is not the admin's can read.
Real browser, BUILT frontend, the REAL routes behind it: the engines and books are the made-up ones of
backend/app/api/test_standard_view_routes.py, so the server's mask and the pages are tried together. Every page and every
strategy's panel is searched: the text, the tooltips and the labels nobody sees. Like test_ui_car.py it may run while Scalp
is open: the page is served on a port of its own and the browser can reach nothing else.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_standard_view.py [--shots FOLDER] [--only panels,kill,pages]   [CHROME=/path/to/chrome]
"""
import json
import os
import re
import socket
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402

HOME_CONN = U.get_conn                                                 # the throw-away HOME's own database: the pages' book
import app.api.test_standard_view_routes as FX                         # noqa: E402  the made-up engines and what they hold
import app.db.sqlite as SQ                                             # noqa: E402

SQ.get_conn = HOME_CONN
FX.CR._db_path = FX.IC._ic_db_path = lambda: str(SQ.DB_PATH)
from app.api import (account_guard_routes, fleet_today_routes, futures_candles_routes, live_sizer_routes, margin_log_routes,       # noqa: E402
                     paper_trades_routes, payoff_routes, statement_routes, strategy_visibility_routes, trade_history_routes)
from app.license import license_state                                  # noqa: E402
from app.routes import config_routes                                   # noqa: E402

LEVEL = ["standard"]
license_state.ui_level = lambda: LEVEL[0]
license_state.is_usable = lambda: True
license_state.license_allows_strategy = lambda sid: True
fleet_today_routes.CACHE_TTL_S = 0

_quiet = list(U.app.router.routes)                                     # the real routes go before the quiet catch-alls
for m in (FX.BRK, FX.CR, FX.EMC, FX.HA, FX.IC, FX.ORB, FX.S1, FX.S3, FX.S5, FX.SEL, FX.TMA, FX.TMA2, FX.TS, FX.TSG1, FX.TSG2, FX.VET,
          account_guard_routes, config_routes, fleet_today_routes, futures_candles_routes, live_sizer_routes, margin_log_routes, paper_trades_routes, payoff_routes,
          statement_routes, strategy_visibility_routes, trade_history_routes):
    U.app.include_router(m.router)
_real = [r for r in U.app.router.routes if r not in _quiet]

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
U.start(PORT)
U.app.router.routes[:] = _real + _quiet
from playwright.sync_api import sync_playwright                        # noqa: E402

MAC = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = os.environ.get("CHROME") or (MAC if os.path.exists(MAC) else "/usr/bin/google-chrome")
arg = lambda name: sys.argv[sys.argv.index(name) + 1] if name in sys.argv else None   # noqa: E731
SHOTS, ONLY = arg("--shots"), arg("--only")
SET = U.app_settings_api.SETTINGS_FILE
SET.parent.mkdir(parents=True, exist_ok=True)
NOW, CE, PE, FAR_CE, FAR_PE = FX.NOW, FX.CE, FX.PE, FX.FAR_CE, FX.FAR_PE
WIDE, PHONE = (1440, 900), (390, 844)
fails, N = [], [0]


def check(tc, cond, msg, detail=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + ("" if cond else f"\n        -> {str(detail)[:900]}"), flush=True)
    if not cond:
        fails.append(tc)


# ── the pages' book: trades of both books, open and closed today, with every kind of reason ────────────
def put(table, **row):
    HOME_CONN().execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))


def trade(book, sid, gid, cls, sym, side, ent, ext=None, why=None, qty=650, table=None, ago=900):
    t0, t1 = NOW - ago, None if ext is None else NOW - 60
    pts = None if ext is None else (ent - ext if side == "SHORT" else ext - ent)
    n = f"{sid}-{gid}-{cls}-{sym}-{book}"
    if table:
        put(table, group_id=gid, mode=book, direction={"SHORT": "SELL"}.get(side, "BUY") if table != "vet_trades" else side, tradingsymbol=sym, token=1,
            instrument_type=sym[-2:], strike=23500.0, expiry="2026-11-17", qty=qty, entry_ts=t0, entry_price=ent, exit_ts=t1, exit_price=ext, exit_reason=why,
            status="OPEN" if ext is None else "CLOSED", pnl=None if pts is None else pts * qty, charges=None if pts is None else 60.0,
            net_pnl=None if pts is None else pts * qty - 60, **(({"sl": ent * 1.5, "tp": ent * .2} if side == "SHORT" else {}) if table == "tma2_trades" else {"leg_role": cls, "leg_action": "SELL", "lots": 10, "lot_size": 65}))
    elif book == "LIVE" and sid not in ("ORB_V1", "EMC_V1", "BRK_V1"):
        put("trades", trade_id=n, strategy_id=sid, slot=cls, symbol=sym, token=1, entry_time=t0, entry_price=ent, qty=qty, buy_order_id="X", sl_price=ent * 1.4, tp_price=0,
            tp_mode="MANUAL", state="PROTECTED" if ext is None else "CLOSED", exit_time=t1, exit_price=ext, exit_reason=why, trade_direction=side, group_id=gid, trade_class=cls, created_at=t0)
    else:
        put("paper_trades", paper_trade_id=n, strategy_name=sid, trade_mode=book, symbol=sym, token=1, side=sym[-2:], trade_direction=side, entry_time=t0, entry_price=ent,
            candle_ts=t0, sl_price=ent * .8, tp_price=ent * 1.6, rr=1, lots=qty // 65, lot_size=65, qty=qty, exit_time=t1, exit_price=ext, exit_reason=why,
            pnl_points=pts, pnl_value=None if pts is None else pts * qty, total_charges=None if pts is None else 50.0, net_pnl=None if pts is None else pts * qty - 50,
            state="OPEN" if ext is None else "CLOSED", created_at=t0, group_id=gid, trade_class=cls)


def seed():
    from app.engine.tma2.tma2_common import TMA2Repo
    from app.engine.vet.vet_common import VetRepo
    TMA2Repo(str(SQ.DB_PATH)).ensure_schema()
    VetRepo(str(SQ.DB_PATH)).ensure_schema()
    for sid, gid, a, b in (("ORB_V1", "ORB", "TARGET", "SL"), ("EMC_V1", "EMC", "INDEX_SL", "READING"), ("BRK_V1", "09:25", "OCO_SL", "EOD_SQUARE_OFF")):
        trade("PAPER", sid, gid + "a", "L1", CE, "LONG", 170.0, 150.0, a)
        trade("PAPER", sid, gid + "b", "L1", PE, "LONG", 160.0, 190.0, b)
        trade("LIVE", sid, gid + "c", "L1", CE, "LONG", 171.0, 151.0, a)
        trade("PAPER", sid, gid + "d", "L1", PE, "LONG", 175.0)
    for book in ("PAPER", "LIVE"):
        for cls, sym, d, e, x, why in (("L1", CE, "SHORT", 80.0, 40.0, "NEXT_OPEN"), ("L2", PE, "SHORT", 75.0, 105.0, "SL"), ("L3", FAR_CE, "LONG", 4.0, 1.0, "NEXT_OPEN"),
                                       ("L4", FAR_PE, "LONG", 4.0, 1.0, "NEXT_OPEN"), ("L2ADJ", PE, "LONG", 105.0, 120.0, "ADJ_TRAIL")):
            trade(book, "IC_V2", "ICa", cls, sym, d, e, x, why)
            if cls != "L2ADJ":
                trade(book, "IC_V2", "ICb", cls, sym, d, e)
                trade(book, "TSG_V1", "TSa", cls, sym, d, e, x, "IV_SL" if cls == "L2" else "MTM_BANK")
        trade("PAPER", "TSG_V1", "TSb" + book, "CE", CE, "SHORT", 81.0)
        for d, sym, e, x in (("SHORT", CE, 95.0, 40.0), ("LONG", FAR_CE, 5.0, 1.0)):
            trade(book, "TMA_V2", "T1" + book, "", sym, d, e, x, "XOVER", table="tma2_trades")
            trade(book, "TMA_V2", "T2" + book, "", sym, d, e, table="tma2_trades")
            trade(book, "VET_V1", "V1" + book, "MAIN" if d == "SHORT" else "WING", sym, d, e, x, "SIGNAL_EXIT", table="vet_trades")
    for sid in ("IC_V1", "IC_V4"):                                     # they ship switched off, and the Dashboard leaves out what is off and holds nothing
        config_routes.save_strategy_config(sid, {**config_routes.load_strategy_config(sid), "trade_execution_mode": "PAPER"})
    from app.db import futures_candles_repo
    futures_candles_repo.init_table()                                  # Bobbin's and Baobab's chart, with the values the strategies read
    day = int(datetime(2026, 12, 24, 9, 15, tzinfo=timezone(timedelta(hours=5, minutes=30))).timestamp())
    for i in range(60):
        px = 51000 + 40 * (i % 9)
        put("futures_candles", symbol="BANKNIFTY26DECFUT", timeframe="3m", ts=day + 180 * i, open=px, high=px + 30, low=px - 30, close=px + 10, bb_middle=px, bb_upper=px + 90,
            bb_lower=px - 90, rsi_raw=55.0, rsi_smooth=54.0, supertrend=px - 70, st_direction="UP", supertrend_v2=px - 60, st_direction_v2="UP", r1=51300, s1=50900,
            signal_action="ENTER_CE" if i == 40 else None, signal_action_v2="ENTER_PE" if i == 44 else None)
    HOME_CONN().commit()


# ── the search ─────────────────────────────────────────────────────────────────────────────────────
NAMES = {"SCALP_V1": "Scala", "SCALP_V3": "Scenic", "SCALP_V5": "Scribe", "BB_V1": "Bobbin", "BB_V2": "Baobab", "HA_V1": "Harbor", "IC_V1": "Indica", "IC_V2": "Icarus",
         "IC_V4": "Icefield", "TMA_V1": "Tomahawk", "TMA_V2": "Timberwolf", "TSG_V1": "Tigris", "TSG_V2": "Tigris 2", "VET_V1": "Velvet", "ORB_V1": "Outrider",
         "EMC_V1": "Ember", "BRK_V1": "Breaker"}
ID = r"\b(?:SCALP|IC|TSG|TMAK?|BB|HA|VET|ORB|EMC|BRK|STFC|FIB)[ _-]?V\d\b|\bIron condor|\bTime strangle|\bHeikin|\bBollinger"
RULE = (r"\bSL\b|\bTP\b|stop[- ]?loss|\btargets?\b|\btrail\w*|\bwings?\b|\bhedge\w*|\bstrangles?\b|\bcondors?\b|\bbreakouts?\b|\bEMA\w*|super ?trend|cross-?over|\bxover\b"
        r"|\badjust\w*|\bkicker\b|\bre-?entr\w+|\bcut-?off\b|\bpremium\b|\bdte\b|\bIV\b|\bVWAP\b|next_open|\beod\w*|\bmtm_\w+|\bGTTs?\b|\bsignals?\b|\bBible\b|\bEditions?\b"
        r"|losing trades|a day at most|trades? a (?:day|session)|second trade|closed by \d\d:\d\d|\b\w+_(?:SL|TP|EXIT|FLIP|TRAIL|BANK)\b|\d+(?:\.\d+)?% ?(?:stop|target)|\bstops?\b")
SEARCH = re.compile(f"{ID}|{RULE}", re.I)
READ = """() => { const out = [document.body.innerText];
  document.querySelectorAll('*').forEach((e) => { for (const a of ['title', 'aria-label', 'placeholder', 'alt', 'data-tip']) { const v = e.getAttribute(a); if (v) out.push(v); }
    if (e.tagName === 'OPTION' || (e.tagName === 'title' && e.closest('svg'))) out.push(e.textContent); });
  return out.join('\\n'); }"""


# What everybody may read: the Stop button, and that a pause leaves open trades their exits.
OPEN = re.compile(r"Stop trading|^Stop$|Stop new trades|Pause stops new live trades|Open trades keep their stops and (?:still )?exits?|whistle on target|plus the adjustments above"
                  r"|close it in Kite and delete its stop order \(GTT\) there too"     # the Stop window, about the user's own position
                  # ── UI_ONE_LOOK_20261225 ── (TD-360) the one panel: the bar is worked out from entry and price now, the kind from the user's own legs
                  r"|of the sold premium (?:earned|lost)|^Iron condor(?= · )", re.M | re.I)
words = lambda s: f"{int(s[-7:-2]):,} {s[-2:]}"                         # the panel and its closed list say "23,500 CE"   # noqa: E731
says = lambda sid: [words(s) for s in OWN[sid]]                        # noqa: E731


def found(text):
    return sorted({(m.group(0), line.strip()[:110]) for line in OPEN.sub("", text).split("\n") for m in SEARCH.finditer(line)})


def reply(body):
    return lambda route: route.fulfill(json=body)


def open_page(b, size, path="/", level="standard", layout="modern", focus=None, over=None, panel="new"):
    LEVEL[0] = level
    SET.write_text(json.dumps({"dashboard_layout": layout, "theme": "arcade"}))
    ctx = b.new_context(viewport={"width": size[0], "height": size[1]}, timezone_id="Asia/Kolkata", device_scale_factor=2 if size[0] < 700 else 1)
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.add_init_script("if (!localStorage.getItem('scalp.strategyHost.focusId')) { localStorage.setItem('scalp.strategyHost.focusId', %s); localStorage.setItem('scalp.strategyHost.recentOpen', '1'); localStorage.setItem('scalp.panel', %s); }" % (json.dumps(focus or "IC_V2"), json.dumps(panel)))
    routes = {"**/system/license": dict(U.LICENSE, ui_level="admin" if level == "admin" else "user", strategies=["*"], status="VALID", valid=True),
              "**/market_indices": {}, "**/positions/today*": {"open": [], "closed": [], "totals": {"realised": 0, "unrealised": 0, "total": 0}, "accounts": {"zerodha": {"ok": True}}},
              "**/ltp_snapshot": {CE: 62.0, PE: 111.0, FAR_CE: 2.0, FAR_PE: 2.2, "NIFTY50": 23415.0},
              "**/api/setup/status": SETUP, "**/api/setup/strategies": {"ok": True, "max_lots": 999, "live_allowed": True, "strategies": [{"id": s, "mode": "PAPER", "lots": 1} for s in NAMES]},
              **(over or {})}
    for url, body in routes.items():
        pg.route(url, body if callable(body) else reply(body))
    pg.goto(f"http://preview.test:{PORT}/#{path}", wait_until="domcontentloaded")
    pg.wait_for_selector("nav a", timeout=30000)
    return pg


SETUP = {"needed": False, "is_admin": False, "is_vps": False, "kite": {"logged_in_today": True, "api_key_hint": "ab…yz"}, "telegram": {},
         "steps": {"kite_app": True, "kite_keys": True, "kite_login": True, "strategies": True}}


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        size = pg.viewport_size
        pg.set_viewport_size({"width": size["width"], "height": min(4200, max(size["height"], pg.evaluate("document.documentElement.scrollHeight")))})
        pg.wait_for_timeout(200)
        pg.screenshot(path=os.path.join(SHOTS, name + ".png"))
        pg.set_viewport_size(size)


PANEL = "[data-testid=calm-focus]"


def go(pg, focus=None, path=None, wait=()):
    """The same window again: another strategy in focus, or another page. Waits for the words that must be there."""
    if focus:
        pg.evaluate("(f) => localStorage.setItem('scalp.strategyHost.focusId', f)", focus)
        pg.reload(wait_until="domcontentloaded")
    else:
        pg.evaluate("(h) => { location.hash = h; }", path)
    try:
        pg.wait_for_function("([box, w]) => { const t = (document.querySelector(box)?.innerText || '').toLowerCase(); return w.every((s) => t.includes(s.toLowerCase())); }",
                             arg=[PANEL if focus else "body", list(wait)], timeout=12000)
    except Exception:                                                  # the check that follows says what is missing
        pass
    pg.wait_for_timeout(500)


def part(name):
    return not ONLY or name in ONLY.split(",")


def panels(b, size):
    """Every strategy's panel, with a trade in it."""
    where = "desktop" if size is WIDE else "phone"
    pg = open_page(b, size)
    leak, bare, wide, shut = [], [], [], ""
    for sid in OWN:
        own = says(sid)
        go(pg, focus=sid, wait=[NAMES[sid], *own])
        leak += [(sid, *h) for h in found(pg.evaluate(READ))]
        mine = pg.locator(PANEL).inner_text() if pg.locator(PANEL).count() else ""
        bare += [(sid, s) for s in own if s not in mine] + ([] if mine.lower().startswith(NAMES[sid].lower() + "\n") else [(sid, "not its panel: " + mine[:60])])
        if not pg.evaluate("() => document.documentElement.scrollWidth <= innerWidth + 1"):
            wide.append(sid)
        if sid == "TMA_V2":                                            # its closed list is worded in the browser; on a phone it is made of cards
            shut = re.split("closed positions", mine, flags=re.I)[-1]
        shot(pg, f"standard-{where}-{sid}")
    n = "0024" if size is WIDE else "0025"
    check(f"TC-UIRUL-{n}", len(OWN) == 17 and not leak, f"{where}: no internal name and no rule on the panels of all 17 strategies, not even in a tooltip", leak)
    check(f"TC-UIRUL-{n}", not bare and not pg.errors, f"{where}: the contracts of the user's own trades are there", (bare, pg.errors))
    check("TC-UIRUL-0031", f"with {words(FAR_CE)}" in shut and "hedge" not in shut and "CLOSED" not in shut, f"{where}: a closed spread names its second contract, not its part, and gives no reason", shut)
    if size is PHONE:
        check(f"TC-UIRUL-{n}", not wide, "phone: no panel is wider than the screen", wide)
    pg.context.close()


def admin(b):
    """The same search on the admin's panels: it finds the rules there, so it is not blind, and the admin still has them."""
    pg = open_page(b, WIDE, level="admin")
    without = []
    for sid in ("ORB_V1", "EMC_V1", "BRK_V1", "VET_V1", "IC_V2", "TMA_V2", "TSG_V2", "HA_V1"):
        go(pg, focus=sid, wait=says(sid))
        if not found(pg.locator(PANEL).inner_text()):
            without.append(sid)
    check("TC-UIRUL-0026", not without, "the admin's panels still say the rules (and the search above is not blind)", without)
    pg.context.close()


KILLED = {"ok": False, "closed": 1, "remaining": 2, "mode_flipped": False, "detail": [
    "manager not running", "weekend kicker still open — sell it by hand", f"L2ADJ {PE} still open", f"GTT 445566 on {CE} (L1) STILL ARMED — delete in Kite, then retry", "2 open IC row(s) still in trades DB",
    "watching: flips to PAPER when flat", "engine id=140234 ERROR square_off: list index out of range", "BRK_V1 closed 1"]}


def kill(b):
    """KILL and its report, on a strategy that has a panel of its own. The strategies' answers are canned: what they can say is in backend/app/execution/kill_switch.py."""
    def scene(report, level="standard"):
        pg = open_page(b, WIDE, focus="BRK_V1", level=level, panel="old", over={   # ── EMBER_F_20270101 ── (was Ember: it has the one panel everywhere now, without this bar)
            "**/api/kill/eligibility": {"BRK_V1": {"eligible": True, "mode": "PAPER", "reason": "LIVE group open (mode PAPER)"}}, "**/api/kill/BRK_V1": report})
        pg.get_by_role("button", name="KILL").click()
        pg.get_by_role("button", name=re.compile("KILL|CONFIRM", re.I)).first.click()
        pg.wait_for_timeout(900)
        text = pg.evaluate(READ)
        pg.context.close()
        return text

    t = scene(KILLED)
    check("TC-UIRUL-0027", not found(t.replace("GTT 445566", "")) and not re.search(r"manager|engine|ERROR|weekend|L2ADJ|index out|trades DB", t),
          "after KILL a standard user reads no note of the program and no rule", (found(t), re.findall(r".*(?:manager|engine|ERROR|weekend|L2ADJ|index out|trades DB).*", t)))
    missing = [w for w in ("Breaker", f"{PE} still open", f"An order for {CE} (GTT 445566) is still active", "switched to PAPER by itself") if w not in t]
    check("TC-UIRUL-0027", not missing, "... but which contract is still open, which order is left at the broker, and what happens next", missing)
    t = scene({"ok": False, "error": "ADAPTER_ERROR: KeyError('BRK_V1')", "closed": 0, "remaining": None, "mode_flipped": False, "detail": ["Traceback (most recent call last)"]})
    check("TC-UIRUL-0028", "Look in Kite now" in t and not re.search(r"ADAPTER|KeyError|Traceback|BRK_V1", t), "KILL that broke off: look in Kite now, and no program text", re.findall(r".*(?:ADAPTER|KeyError|Traceback|BRK_V1|Kite now).*", t))
    t = scene(KILLED, level="admin")
    check("TC-UIRUL-0028", all(d in t for d in KILLED["detail"]), "the admin reads the report line by line as before", [d for d in KILLED["detail"] if d not in t])


# ── the pages ──────────────────────────────────────────────────────────────────────────────────────
NEW_TRADES = os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "components", "trades", "TradeList.jsx"))
IDS = {"strategy", "strategy_id", "strategy_name", "id", "key", "sid", "group_id", "trade_id", "paper_trade_id", "paths"}      # the pages put the code name in their place


def told(pg, path):
    """The rule fields and rule words in what the server answers this page's question with."""
    text = pg.evaluate("u => fetch(u).then(r => r.text())", f"http://preview.test:47321{path}")
    try:
        ans = json.loads(text)
    except ValueError:                                                 # a page or a file, not an answer with fields
        ans = {"text": text}
    return [f"{at}={v!r}"[:90] for at, k, v in FX.walk(ans) if (k in FX.RULE_KEYS and not k.endswith("lots") and v not in (None, False, "", [], {}))      # the number of lots is typed by the user
            or (isinstance(v, str) and k not in IDS and found(v))]


def pages(b):
    """Every page of the app and what is a click away on it: tabs, folded parts, a trade's legs, every strategy's settings, the files."""
    asked = set()
    for size, where in ((WIDE, "desktop"), (PHONE, "phone")):
        pg = open_page(b, size)
        pg.on("request", lambda r: asked.add(r.url.split(":47321", 1)[1]) if r.method == "GET" and ":47321/" in r.url else None)
        hits, seen = [], []

        def look(name, text=None):
            pg.wait_for_timeout(400)
            seen.append(name)
            text = text or pg.evaluate(READ)
            if name.startswith(("paper-trades", "analytics")):         # a position's name there comes from its legs alone, the same for every strategy (groupTrades.js positionName)
                text = re.sub("Iron condor|Strangle", "", text)
            hits.extend((name, *h) for h in found(text))
            if not name.endswith(":file"):
                shot(pg, f"standard-{where}-page-{name.replace(':', '-')}")

        def unfold():
            """Opens what is folded, a page's own drop-down lists and the first trades included."""
            for sel in ("main button[aria-expanded=false]", "[data-trade][aria-expanded=false]"):
                for el in pg.locator(sel).all()[:12]:
                    try:
                        el.click(timeout=1500)
                    except Exception:                                  # it went away when another one opened
                        continue

        for path, word in (("/", "Ember"), ("/connections", "Zerodha"), ("/setup", "Ember"), ("/settings", "Ember")):
            go(pg, path=path, wait=[word])
            look(path.strip("/") or "dashboard")
        for sid, name in NAMES.items():
            pg.get_by_text(name, exact=True).first.click()
            look(f"settings:{sid}")
        pg.get_by_text("App Settings", exact=True).first.click()
        look("settings:app")
        for path in ("/paper-trades", "/analytics") if NEW_TRADES else ():
            go(pg, path=path, wait=["Ember"])
            for tab in [t.get_attribute("data-tab") for t in pg.locator("[data-tab]").all()] or [""]:
                if tab:
                    pg.locator(f"[data-tab={tab}]").first.click()
                    pg.wait_for_timeout(500)
                unfold()
                look(f"{path.strip('/')}:{tab}")
                save = pg.get_by_role("button", name=re.compile("CSV")).first
                if tab == "trades" and save.count() and where == "desktop":
                    with pg.expect_download() as d:
                        save.click()
                    look(f"{path.strip('/')}:file", open(d.value.path(), encoding="utf-8").read())
        go(pg, path="/", wait=["Ember"])
        pg.locator("[data-testid=stop-trading]").first.click()         # not pressed further than the question before "close everything"
        look("stop:choose")
        pg.get_by_role("button", name=re.compile("^Close everything")).first.click()
        look("stop:confirm")
        for old in ("classic", "legacy"):                              # the Dashboard's two other layouts
            SET.write_text(json.dumps({"dashboard_layout": old, "theme": "arcade"}))
            pg.goto(f"http://preview.test:{PORT}/#/", wait_until="domcontentloaded")
            pg.reload(wait_until="domcontentloaded")
            go(pg, path="/", wait=["Ember"])
            look(old)
        check("TC-UIRUL-0029", len(seen) >= 26 and not hits and not pg.errors, f"{where}: no internal name and no rule on any page, in the settings of any strategy, in the files or in the Stop window ({len(seen)} looks)",
              (len(seen), hits, pg.errors))
        if size is WIDE:
            pg.context.close()
    if not NEW_TRADES:
        print("  -  the Trades and Analytics pages were not looked at: this tree has the old ones")
    real = sorted({u for u in asked if any(r.path_regex.match(u.split("?")[0]) for r in _real if "GET" in (r.methods or ()))})
    leak = {u: bad for u in real for bad in [told(pg, u)] if bad}
    check("TC-UIRUL-0030", len(real) >= 20 and not leak, f"the {len(real)} answers behind these pages name no rule either", leak or real)
    pg.context.close()


# The contracts each made-up strategy holds (test_standard_view_routes.py); Bobbin and Baobab have only a chart on their panel.
OWN = {"SCALP_V1": [CE, FAR_CE], "SCALP_V3": [PE], "SCALP_V5": [CE], "BB_V1": [], "BB_V2": [], "HA_V1": [CE], "IC_V1": [CE, PE, FAR_CE], "IC_V2": [CE, PE, FAR_CE], "IC_V4": [CE, PE, FAR_CE],
       "TMA_V1": [PE, FAR_PE], "TMA_V2": [PE, FAR_PE, CE], "TSG_V1": [CE, PE, FAR_CE], "TSG_V2": [CE, PE, FAR_CE], "VET_V1": [CE], "ORB_V1": [CE], "EMC_V1": [CE], "BRK_V1": [CE]}

seed()
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
    if part("panels"):
        panels(b, WIDE)
        panels(b, PHONE)
        admin(b)
    if part("kill"):
        kill(b)
    if part("pages"):
        pages(b)
    b.close()
print(f"\n{N[0] - len(fails)}/{N[0]} checks passed")
sys.exit(1 if fails else 0)
