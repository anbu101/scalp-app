"""
test_ui_ember.py — EMBER_F_20270101 (TD-438): EMC_V1 "Ember", Edition F, on the Backtest page, and a run of the older rules (Edition E) beside it.
Real browser, BUILT frontend, the REAL /api/backtest routes and queue. One run goes through the REAL runner on the made-up market of Sphinx's tests
(backend/app/backtest/snx/fixture_snx.py, July and August 2024). That market does not trade every way in, so the other runs come from a stand-in: it settles the
settings with ember_runner.merge_cfg and returns made-up trades in the runner's own shape and words (ember_runner._book, _summarize).
Like test_ui_snx.py it may run while Scalp is open: the page is served on a port of its own, and the browser is told to send :47321 there and
every other host nowhere.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_ember.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome] [BUILD=folder of the built page]
"""
import json
import os
import random
import re
import socket
import sys
import time
import urllib.request
import uuid
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
from app.api.backtest_routes import router as backtest                 # noqa: E402
from app.backtest.charges.charges_model import charges_for_long_trade  # noqa: E402
from app.backtest.emc import backtest_emc_runner as OLD_RUNNER         # noqa: E402
from app.backtest.emc import ember_runner as NEW_RUNNER                # noqa: E402
from app.backtest.engine.dte_lots import lots_for_day, parse_dte_lot_mult   # noqa: E402
from app.backtest.repo import backtest_repo as RUNS                    # noqa: E402
from app.backtest.snx import fixture_snx as FX                         # noqa: E402
from app.backtest.snx import sphinx_data as SD                         # noqa: E402
from app.utils.app_paths import APP_HOME                               # noqa: E402

assert str(APP_HOME).startswith(U.TMP), APP_HOME
(APP_HOME / "backtest").mkdir(parents=True, exist_ok=True)
M = FX.market(APP_HOME / "backtest")
# the made-up market has its own early days, its own recorder start and its own wrong BankNifty contract
SD.NIFTY_EARLY_DAYS, SD.RECORDER_FROM, SD.NOT_MONTHLY = M["early"], FX.REC_FROM, frozenset((FX.BAD_MONTHLY,))
U.RC.runs_db_path = lambda: str(APP_HOME / "backtest" / "backtest.db")
U.BUILD = Path(os.environ.get("BUILD") or U.BUILD)
_quiet = list(U.app.router.routes)
U.app.include_router(backtest)
U.app.router.routes[:] = [r for r in U.app.router.routes if r not in _quiet] + _quiet

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
SHOTS = os.environ.get("SHOTS") or (sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else "")
CHROME = os.environ.get("CHROME") or next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",) if os.path.exists(c)), None)
fails, N = [], [0]

# ── the made-up market: Tuesdays end NIFTY's week, Thursdays Sensex's ──
NIFTY_WAYS, SENSEX_WAYS = ("pause", "trend", "turn", "trap"), ("pause", "trend", "morning")
PARTS = ["Pause", "Trend", "Turn", "Trap", "Morning put"]
ENDS = {"pause": ("READING", "SL", "INDEX_SL"), "trend": ("XOVER", "SL", "EOD"), "turn": ("TP", "SL", "EOD"), "trap": ("INDEX_TP", "INDEX_SL", "TIME"), "morning": ("TP", "SL", "EOD")}
NOTES, ASKED = [], []                                                  # what the next run says about its data; the settings every run was asked with


def ahead(d, weekday):
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


def made_up(cfg, d0, d1):
    rnd, out, d = random.Random(11), [], d0
    while d <= d1:
        nifty, sensex = ahead(d, 1), ahead(d, 3)
        ix = "S" if cfg["sensex_expiry_on"] and d == sensex else "N"
        expiry = sensex if ix == "S" else nifty
        left = sum((d + timedelta(days=k)).weekday() < 5 for k in range(1, (expiry - d).days + 1))
        parts = [p for p in (SENSEX_WAYS if ix == "S" else NIFTY_WAYS + (("morning",) if left == 0 else ())) if cfg[f"{p}_on"] and (left <= 2 or p not in ("trap", "morning"))]
        lots, tag = lots_for_day(cfg["lots"], parse_dte_lot_mult(cfg["dte_lot_mult"]), left)
        if d.weekday() < 5 and parts and lots and rnd.random() < 0.72:
            part, m, side = rnd.choice(parts), rnd.randint(41, 200), 1
            if part in ("morning", "trap") or left > 2:
                side = int(part in ("morning", "trap"))
            else:
                side = rnd.randint(0, 1)
            why = rnd.choice(ENDS[part])
            base, step = (26000 + rnd.randint(-8, 8) * 50, 50) if ix == "N" else (84500 + rnd.randint(-8, 8) * 100, 100)
            a = round(rnd.uniform(48, 150) if ix == "N" else rnd.uniform(140, 395), 2)
            b = round({"SL": a * .7, "TP": a * 2}.get(why, a * rnd.uniform(.78, 1.75)), 2)
            lot, slip, ends = NEW_RUNNER.lot_of(cfg)(ix, expiry.isoformat()), cfg["slippage_n" if ix == "N" else "slippage_s"], str(expiry)
            qty = lots * lot
            gross = (b - a - 2 * slip) * qty
            paid = charges_for_long_trade(entry_price=a, exit_price=b, qty=qty, exchange="NSE" if ix == "N" else "BSE").total_charges
            out.append(NEW_RUNNER._book(dict(
                day=d, ix=ix, part=part, side=side, strike=float(base), off=rnd.randint(-3, 3), expiry=ends, left=left, m_sig=m - 1, m_in=m, m_out=min(m + rnd.randint(4, 95), 346), lots=lots, qty=qty,
                symbol=f"{'NIFTY' if ix == 'N' else 'SENSEX'}{expiry:%y%b%d}{base}{('CE', 'PE')[side]}".upper(), entry_price=a, exit_price=b, stop=a * .7, target=a * 2 if part in ("turn", "morning") else None,
                gross=gross, charges=paid, net=gross - paid, idx_in=float(base), idx_out=base + rnd.uniform(-60, 90) * step / 50, how="modelled" if len(out) == 5 else None, why=why)))
        d += timedelta(days=1)
    return out


def stand_in(*, db_path, strategy_id, underlying, date_from, date_to, config_override=None, progress_cb=None, cancel_cb=None):
    ASKED.append(dict(config_override or {}))
    if str(date_from) == str(FX.FIRST):
        return REAL(db_path=db_path, strategy_id=strategy_id, underlying=underlying, date_from=date_from, date_to=date_to, config_override=config_override, progress_cb=progress_cb, cancel_cb=cancel_cb)
    if OLD_RUNNER.older_rules(config_override):
        return dict(old_result(uuid.uuid4().hex), config=dict(config_override))
    cfg, reason = NEW_RUNNER.merge_cfg(config_override)
    if reason:
        return NEW_RUNNER._abort(cfg, strategy_id, reason)
    trades = made_up(cfg, date_from, date_to)
    diag = {"edition": "F", "started": str(date_from), "days_total": 107, "days_traded": len(trades), "days_nifty": 86, "days_sensex": 21, **({"data_notes": list(NOTES)} if NOTES else {})}
    return {"run_id": str(uuid.uuid4()), "summary": NEW_RUNNER._summarize(trades, diag), "config": cfg, "trades": trades, "strategy_id": strategy_id}


REAL, OLD_RUNNER.run_emc_backtest = OLD_RUNNER.run_emc_backtest, stand_in

# ── a run of the older rules, as the app stored it until 31 Dec 2026 ──
OLD = {"spot_tf": 5, "opt_tf": 5, "ema_fast": 7, "ema_slow": 20, "warmup_sessions": 5, "opt_warmup_sessions": 3, "opt_min_bars": 0, "opt_check": "intrabar", "direction": "BOTH", "first_candle_cross": True,
       "arm_skip_from": "09:30", "arm_skip_to": "11:00", "arm_hyst_pct": 0.0075, "rearm_after_tp": True, "blackout_no_entry": True, "expiry_sl_pts": 18, "expiry_entry_cutoff": "13:15", "sel_prem_min": 150,
       "sel_prem_max": 200, "sel_pick": "highest", "fill_mode": "next_open", "sl_pts": 31, "tp_pts": 100, "trail_on": False, "trail_trigger_pts": 20, "trail_gap_pts": 15, "xover_exit": True, "entry_cutoff": "14:00",
       "eod_square_off": "15:15", "max_trades_per_day": 0, "max_losses_per_day": 4, "lots": 3, "lot_size": 0, "skip_expiry_day": False, "dte_lot_mult": ""}
OLD_LINE = "EMA7/20@5m · ₹150–200 · SL31 · TP100 · noArm09:30-11:00 · noEntryBlk · armD0.0075 · rearmTP · expSL18 · expCut13:15 · L≤4 · cut14:00 · 3L"


def old_result(run_id):
    t0, nets = 1764561600, (4200.0, -3100.0, 2650.0, -3100.0)           # 1 Dec 2025, 09:30 IST
    trades = [SimpleNamespace(tradingsymbol="NIFTY25DEC0226200CE", symbol="NIFTY25DEC0226200CE", instrument_type="CE", strike=26200.0, expiry="2025-12-02", direction="BUY", entry_ts=t0 + i * 86400,
                              entry_price=170.0, sl=139.0, tp=270.0, exit_ts=t0 + i * 86400 + 3600, exit_price=170 + v / 195, exit_reason="TP" if v > 0 else "SL", qty=195, pnl=v, charges=80.0, net_pnl=v - 80,
                              ambiguous_fill=False, max_adverse=None, max_favorable=None, condition="EMA7×20 up · 5m", synthetic=False, synth_kind=None) for i, v in enumerate(nets)]
    return {"run_id": run_id, "trades": trades, "config": dict(OLD), "strategy_id": "EMC_V1", "summary": {
        "total_trades": 4, "wins": 2, "losses": 2, "win_rate": 50.0, "gross_pnl": sum(nets), "total_charges": 320.0, "net_pnl": sum(nets) - 320, "max_drawdown": 3710.0, "ambiguous_fills": 0, "diag_emc": {"setups": 9}}}


def check(tc, ok, name, note=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  — {str(note)[:600]}" if note != "" and not ok else ""), flush=True)
    if not ok:
        fails.append(tc)


def api(path, method="GET", body=None):
    q = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(q, timeout=20) as r:
        return json.loads(r.read())


def shot(pg, name, full=True):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, f"{name}.png"), full_page=full)


OVER = """(sel) => [...document.querySelectorAll(sel + ', ' + sel + ' *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1 && !e.closest('[data-scrolls]')
  && ![...function* (x) { for (let p = x.parentElement; p; p = p.parentElement) yield p; }(e)].some(p => ['auto', 'scroll'].includes(getComputedStyle(p).overflowX)))
  .map(e => e.tagName + ' ' + e.textContent.slice(0, 40))"""
SMALL = """(sel) => [...document.querySelectorAll(sel + ' *')].filter(e => e.offsetParent && [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 11)
  .map(e => e.textContent.slice(0, 40))"""
# the chips above a run's results stay inside their card
CHIPS = """() => { const card = [...document.querySelectorAll('div')].filter(d => /^Run parameters ·/i.test(d.textContent.trim())).pop(), edge = card.getBoundingClientRect().right;
  return [...card.querySelectorAll('*')].filter(e => e.getBoundingClientRect().right > edge + 1).map(e => e.textContent.slice(0, 60)); }"""
# the four tables of a run stand under each other: the right edge of every column, and the cells whose text does not fit into them
COLUMNS = """() => ['way', 'index', 'left', 'year'].map(k => [...document.querySelectorAll(`[data-ember-by-${k}] th`)].map(t => Math.round(t.getBoundingClientRect().right)))"""
CUT = """() => [...document.querySelectorAll('[data-ember-by-way], [data-ember-by-index], [data-ember-by-left], [data-ember-by-year]')].flatMap(d => [...d.querySelectorAll('th, td')])
  .filter(c => c.scrollWidth > c.clientWidth + 1).map(c => c.textContent)"""
form = lambda pg: pg.locator("[data-ember-form]")                      # noqa: E731
said = lambda pg: pg.locator("[data-ember-sentence]").inner_text()    # noqa: E731
body = lambda pg: pg.locator("body").inner_text()                     # noqa: E731
line = lambda pg: re.sub(r"\s+", " ", body(pg))                       # noqa: E731
# the input under a label of the form
field = lambda pg, label: form(pg).locator(f"xpath=.//span[normalize-space(text())='{label}']/following::*[self::input or self::select][1]")   # noqa: E731
switch = lambda pg, label: form(pg).locator("label", has=pg.locator(f"xpath=.//b[.='{label}.']")).locator("select")                             # noqa: E731
chip = lambda pg: form(pg).get_by_role("button", name=re.compile("standard settings"))                                                          # noqa: E731
tab = lambda pg, name: pg.get_by_role("button", name=name, exact=True).first.click()                                                        # noqa: E731


def open_page(b, w=1440, h=1000, theme="dark", level="admin", stored=None):
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata")
    pg = ctx.new_page()
    pg.set_default_timeout(8000)
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}');")
    if stored:                                                         # what this browser kept from before
        pg.add_init_script(f"if (!localStorage.getItem({json.dumps(stored[0])})) localStorage.setItem({json.dumps(stored[0])}, {json.dumps(json.dumps(stored[1]))});")
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level=level)))
    pg.route("**/api/app/settings", lambda r: r.fulfill(json={"theme": theme, "settings": {"pages": {"backtest": True}}, "pages": {"backtest": True}}))
    pg.goto("http://preview.test:47321/#/backtest")
    if level == "admin":
        pg.get_by_role("button", name=re.compile("^EMC V1")).click(timeout=15000)
        form(pg).wait_for(timeout=10000)
    return pg


def dates(pg, d0="2025-09-01", d1="2026-01-30"):
    for i, d in ((0, d0), (1, d1)):
        pg.locator("input[type=date]").nth(i).fill(d)


def run_now(pg, *span):
    dates(pg, *span)
    n0 = len(api("/api/backtest/runs")["runs"])
    pg.get_by_role("button", name=re.compile("Run backtest", re.I)).first.click()
    end = time.time() + 120                                            # the real runner reads the option chains first
    while time.time() < end and len(api("/api/backtest/runs")["runs"]) == n0 and not (api("/api/backtest/run/status") or {}).get("error"):
        time.sleep(.2)
    pg.locator("[data-ember-by-way]").wait_for(timeout=20000)
    pg.wait_for_timeout(500)
    return stored_run(api("/api/backtest/runs")["runs"][0]["run_id"])


def stored_run(run_id):
    got = api(f"/api/backtest/runs/{run_id}")
    meta = got.get("run") or got
    return run_id, got["trades"], json.loads(meta["config"]) if isinstance(meta.get("config"), str) else meta["config"]


def table(pg, sel):
    """{first cell: the other cells} of one of the result tables, its head left out"""
    rows = [[c.strip() for c in r.split("\t")] for r in pg.locator(sel).inner_text().splitlines()]
    return {r[0]: r[1:] for r in rows[1:] if len(r) == 6}


num = lambda s: float(s.replace("₹", "").replace(",", "").replace("−", "-").replace("+", "").replace("%", ""))   # noqa: E731


# how a stored trade is counted here, read apart from the page
way = lambda t: t["condition"].split(" · ")[0]                        # noqa: E731
index = lambda t: "Sensex" if "SENSEX" in t["tradingsymbol"] else "NIFTY"   # noqa: E731
lefts = lambda t: "0 (expiry day)" if "· expiry day |" in t["condition"] else re.search(r"· (\d+) sessions? left \|", t["condition"]).group(1)   # noqa: E731
year = lambda t: str(time.gmtime(t["entry_ts"] + 19800).tm_year)      # noqa: E731


def adds_up(rows, trades, key):
    want = {}
    for t in trades:
        for k in (key(t), "All"):
            q = want.setdefault(k, [0, 0, 0.0])
            q[0], q[1], q[2] = q[0] + 1, q[1] + (t["net_pnl"] > 0), q[2] + t["net_pnl"]
    got = {("All" if k.startswith("All ") else k): v for k, v in rows.items()}
    return sorted(got) == sorted(want) and all(int(got[k][0]) == n and round(num(got[k][1])) == round(100 * won / n) and abs(num(got[k][2]) - net) <= 1 for k, (n, won, net) in want.items()), (got, want)


def main():
    from playwright.sync_api import sync_playwright
    U.start(PORT)
    RUNS.persist_run(dict(old_result("0000000e-0000-4000-8000-000000000000"), meta={"strategy_id": "EMC_V1", "underlying": "NIFTY", "date_from": "2025-12-01", "date_to": "2025-12-31", "created_at": 1767000000, "config": OLD}))
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
            f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        pg = open_page(b)
        print("The form")
        s0, text = said(pg), form(pg).inner_text()
        heads = [h for h in ("SIZE", "SENSEX ON ITS EXPIRY DAY", "WAYS IN", "RULES", "COSTS")]
        at = [re.search(rf"^{h}$", text, re.M | re.I).start() for h in heads]
        check("TC-EMF-0440", chip(pg).inner_text() == "The standard settings" and "10 lots: 650 units of NIFTY, 250 of Sensex." in s0 and "3 Aug 2020 (NIFTY)" in text and "1 Aug 2023 (Sensex)" in text and at == sorted(at)
              and [field(pg, k).input_value() for k in ("Lots", "NIFTY units per lot", "Sensex units per lot", "DTE × lots (0 = skip)")] == ["10", "65", "25", ""]
              and all(switch(pg, k).input_value() == "1" for k in ("Trade Sensex that day", "Pause", "Trend", "Turn", "Trap", "Morning put")),
              "the page opens on the standard settings: 10 lots, 65 and 25 units, everything on, the five parts in order, the stored period in words", (s0, at))
        shot(pg, "form-1440-dark")
        field(pg, "Stop % under the buy").fill("25")
        one, label = said(pg), chip(pg).inner_text()
        chip(pg).click()
        check("TC-EMF-0441", "stop 25% under" in one and label == "Back to the standard settings" and "stop 30% under" in said(pg) and chip(pg).inner_text() == "The standard settings",
              "a change shows in the words and on the button; the button brings the standard settings back", (one, label))
        n = lambda: form(pg).locator("input, select").count()          # noqa: E731
        n0 = n()
        switch(pg, "Pause").select_option(label="Off")
        n1, off1 = n(), said(pg)
        switch(pg, "Trade Sensex that day").select_option(label="Off")
        n2, off2 = n(), said(pg)
        head = line(pg)
        check("TC-EMF-0442", n1 == n0 - 2 and "Pause off." in off1 and n2 == n1 - 3 and "Buys NIFTY weekly options every day." in off2 and "Sensex" not in off2 and "SENSEX ON ITS EXPIRY DAY ·" not in head
              and "One trade at a time: trend, turn, trap and morning put." in head, "a way in that is off takes its own numbers with it, Sensex off takes its lot, its volume and its slippage; the words and the head line follow", (n0, n1, n2, off2, head[:400]))
        chip(pg).click()
        check("TC-EMF-0442", n() == n0 and "AND SENSEX ON ITS EXPIRY DAY · WEEKLY OPTIONS BOUGHT" in line(pg), "and back again", (n0, n()))
        dte = field(pg, "DTE × lots (0 = skip)")
        dte.fill("0:2, 3:0")
        check("TC-EMF-0443", dte.get_attribute("placeholder") == "e.g. 0:0, 5:2" and "By sessions left to the expiry: 0 × 2, 3 no trades, the others as they are." in said(pg) and "Sensex's own expiry day" in form(pg).inner_text(),
              "DTE × lots has Velvet's example, says what was read, and the text under it says what DTE counts", said(pg))
        box = pg.get_by_text("Lot compounding", exact=False)
        check("TC-EMF-0444", box.count() == 0 or not box.first.is_visible(), "Ember trades fixed lots: no lot compounding box")

        print("A run")
        run_id, tr, cfg = run_now(pg)
        sent = ASKED[-1]
        check("TC-EMF-0445", sent["edition"] == "F" and sent["dte_lot_mult"] == {"0": 2, "3": 0} and sent["lot_size_n"] == 65 and sent["lot_size_s"] == 25 and sent["sensex_expiry_on"] is True and len(sent) == len(NEW_RUNNER.DEFAULTS)
              and not any(k.startswith(("lot_comp", "ema_", "sel_")) for k in sent) and len(tr) > 40 and {t["qty"] for t in tr} == {650, 1300, 500}, "Run backtest sends the form's settings, no more and no less, and stores the run", (sent, len(tr), {t["qty"] for t in tr}))
        for sel, key, name in (("[data-ember-by-way]", way, "way in"), ("[data-ember-by-index]", index, "index"), ("[data-ember-by-left]", lefts, "sessions left"), ("[data-ember-by-year]", year, "year")):
            good, note = adds_up(table(pg, sel), tr, key)
            check("TC-EMF-0446", good, f"the table by {name} adds up to the stored trades: trades, share of winners, net", note)
        check("TC-EMF-0446", list(table(pg, "[data-ember-by-way]")) == PARTS + ["All trades"] and list(table(pg, "[data-ember-by-year]")) == ["2025", "2026", "All years"], "in the order of the form; the years by the day bought")
        shot(pg, "result-1440-dark")
        cells = dict(zip([c.inner_text().strip() for c in pg.locator("td[title^='qty ']").all()], [c.get_attribute("title") for c in pg.locator("td[title^='qty ']").all()]))
        check("TC-EMF-0447", cells == {"10L": cells.get("10L"), "20L": cells.get("20L")} and cells["10L"] == "qty 650" and cells["20L"] in ("qty 1300", "qty 500"), "the list of trades counts lots by the index: 650 units are 10 lots of NIFTY, 500 are 20 of Sensex", cells)
        text = line(pg)
        check("TC-EMF-0448", all(t["condition"] in text for t in tr[:20]) and pg.locator("[data-run-notes]").count() == 0 and pg.errors == [], "every trade is listed with the runner's words; no note when the data is whole; no script errors", pg.errors)
        chips = [c for c in ("Edition", "Ways in", "Sensex on its expiry day", "Slippage", "Lots", "DTE lots") if c.lower() not in text.lower()]
        check("TC-EMF-0448", chips == [] and "Ways in: pause · trend · turn · trap · morning put" in text and "0DTE×2 3DTE×0" in text, "the settings of the run stand above its figures", (chips, text[:900]))
        NOTES.append("Sensex candles are missing for 18 Dec 2025: where Sensex's weekly contract ended, NIFTY was tested instead, and the days after can differ from live. Download them on Backtest, Backfill.")
        chip(pg).click()
        field(pg, "Pause: reading over").fill("2.5")
        second = run_now(pg)[0]
        note = pg.locator("[data-run-notes]").inner_text()
        with pg.expect_download() as dl:
            pg.get_by_role("button", name=re.compile("Download CSV")).first.click()
        csv = open(dl.value.path(), encoding="utf-8").read()
        check("TC-EMF-0448", "Some market data is missing." in note and "Sensex candles are missing for 18 Dec 2025" in note and 'DATA NOTES\n"Sensex candles are missing for 18 Dec 2025' in csv, "missing candles are named above the tables and in the CSV", (note, csv[:600]))
        block = csv.split("ENTRY CONDITION P&L\n")[1].split("\n\n")[0].splitlines()[1:]
        check("TC-EMF-0457", sorted(r.split(",")[0] for r in block) == sorted(PARTS) and "POINTS BY YEAR" not in csv, "the CSV has one line for each way in, and no table that adds NIFTY's points to Sensex's", (block, "POINTS BY YEAR" in csv))
        shot(pg, "result-notes-1440-dark")
        NOTES.clear()
        field(pg, "Stop % under the buy").fill("0")
        pg.get_by_role("button", name=re.compile("Run backtest", re.I)).first.click()
        pg.get_by_text("The stop must be above 0% and under 100%").wait_for(timeout=8000)
        check("TC-EMF-0448", len(api("/api/backtest/runs")["runs"]) == 3, "a setting that makes no sense is refused in words and stores nothing")
        chip(pg).click()

        print("The real runner")
        real = open_page(b)
        run_id, tr, cfg = run_now(real, str(FX.FIRST), str(FX.LAST))
        rows = [adds_up(table(real, sel), tr, key)[0] for sel, key in (("[data-ember-by-way]", way), ("[data-ember-by-index]", index), ("[data-ember-by-left]", lefts), ("[data-ember-by-year]", year))]
        check("TC-EMF-0456", cfg == NEW_RUNNER.merge_cfg({"lot_size_n": 65, "lot_size_s": 25})[0] and len(tr) >= 10 and {index(t) for t in tr} == {"NIFTY", "Sensex"} and rows == [True] * 4 and all(t["condition"] in line(real) for t in tr) and real.errors == [],
              "the form's settings go through the real runner as they are, and its trades fill the four tables", (cfg, len(tr), rows, real.errors))
        api(f"/api/backtest/runs/{run_id}", "DELETE")
        real.context.close()

        print("Compare Runs")
        tab(pg, "Compare Runs")
        pg.get_by_role("button", name="Show the main settings", exact=True).first.click()
        pg.wait_for_timeout(400)
        text = line(pg)
        check("TC-EMF-0450", "Edition F · 0DTE×2 3DTE×0" in text and "Edition F · qIn 2.5" in text and OLD_LINE in text and "undefined" not in text, "each run has its line; the run of the older rules has the one it always had", text[:1500])
        shot(pg, "compare-1440-dark")
        pg.get_by_role("button", name="Only what differs", exact=True).first.click()
        pg.wait_for_timeout(300)
        text = line(pg)
        check("TC-EMF-0450", "Days to expiry lot mult: 0 2" in text and "Quiet in 2.5" in text and "Sel premium" not in text and "Ema slow" not in text and pg.errors == [],
              "what sets a run apart is told against Edition F only, never against the older rules", (text[:1500], pg.errors))
        shot(pg, "compare-short-1440-dark")
        ticks = pg.locator("tbody input[type=checkbox]")
        for i in range(3):
            ticks.nth(i).click()
        pg.locator("[data-testid=side-by-side]").click()
        pg.get_by_text("Equity curves (overlay)").wait_for()
        pg.wait_for_function("() => !document.body.innerText.includes('Loading run trades')")
        text = line(pg)
        check("TC-EMF-0450", re.search(r"Quiet in (2 2\.5|2\.5 2)\b", text) and "undefined" not in text and pg.errors == [], "side by side: the runs of Edition F by what differs between them, the older run beside them", (text[:2500], pg.errors))
        shot(pg, "compare-side-1440-dark")
        pg.locator("[data-testid=all-runs]").click()
        for i in range(3):
            ticks.nth(i).click()

        print("A run of the older rules")
        pg.get_by_role("row", name=re.compile("Dec 2025")).get_by_role("button", name="Open", exact=True).first.click()
        pg.locator("[data-ember-older]").wait_for(timeout=8000)
        pg.wait_for_timeout(300)
        text = line(pg)
        want = ("5m spot EMA7/20 cross (candle close)", "₹150–₹200, highest premium, weekly", "option 5m EMA7/20 intrabar", "09:30–11:00, no entries", "0.0075% of EMA slow", "SL −18, no entries ≥13:15", "one at a time, none ≥14:00, stop after 4 losers", "EMA7×20 up · 5m")
        check("TC-EMF-0449", all(w in text for w in want) and pg.locator("[data-ember-older]").inner_text().split() == "Older rules. This run used Edition E of Ember. The form above is for Edition F.".split()
              and pg.locator("[data-ember-by-way]").count() == 0 and "3L" in [c.inner_text().strip() for c in pg.locator("td[title^='qty ']").all()] and chip(pg).inner_text() == "The standard settings" and "undefined" not in text and pg.errors == [],
              "opens with its own settings, its trades in lots of 65, one line that it used the older rules, and the form keeps Edition F", ([w for w in want if w not in text], pg.locator("[data-ember-older]").inner_text(), pg.errors))
        shot(pg, "older-1440-dark")

        print("The queue")
        api("/api/backtest/queue/enqueue", "POST", {"strategy_id": "EMC_V1", "underlying": "NIFTY", "date_from": "2025-12-01", "date_to": "2025-12-31", "config_override": OLD, "label": "EMC_V1 " + OLD_LINE})
        tab(pg, "Queue")
        pg.get_by_text(OLD_LINE).first.wait_for(timeout=8000)
        pg.get_by_role("button", name=re.compile("Add current|Add to queue|Queue current", re.I)).first.click()
        pg.get_by_text("Edition F (standard settings)", exact=True).first.wait_for(timeout=8000)
        shot(pg, "queue-1440-dark")
        row = pg.get_by_role("row", name=re.compile("noEntryBlk")).first
        row.get_by_title("Cancel staged job", exact=False).click()
        row.get_by_title("Requeue this job", exact=False).wait_for(timeout=8000)
        row.get_by_title("Requeue this job", exact=False).click()
        pg.wait_for_timeout(500)
        ASKED.clear()
        api("/api/backtest/queue/start", "POST")
        end = time.time() + 40
        while time.time() < end and len(ASKED) < 2:
            time.sleep(.2)
        old_asked, new_asked = [a for a in ASKED if "edition" not in a], [a for a in ASKED if a.get("edition") == "F"]
        check("TC-EMF-0451", len(old_asked) == 1 and {k: old_asked[0].get(k) for k in OLD} == OLD and len(new_asked) == 1 and new_asked[0]["quiet_in"] == 2 and new_asked[0]["lot_size_s"] == 25,
              "a job of the older rules stands in the queue as before, and started again it runs with exactly its own settings; the form's run beside it is Edition F", ASKED)
        pg.wait_for_timeout(1500)
        pg.context.close()

        print("Sweeps")
        pg = open_page(b)
        dates(pg)
        tab(pg, "Queue")
        pg.get_by_role("button", name=re.compile("Stage a sweep")).click()
        text = body(pg)
        pg.get_by_role("button", name="Ember: Pause: reading over", exact=True).click()
        pg.get_by_placeholder("1.5, 2, 2.5").fill("1.5, 3")
        pg.get_by_role("button", name="Enqueue 2", exact=True).click()
        pg.get_by_text("Staged 2 runs", exact=False).wait_for(timeout=8000)
        swept = lambda: [(j["label"], json.loads(j["config"]) if isinstance(j["config"], str) else j["config"]) for j in api("/api/backtest/queue/status")["jobs"] if "sweep" in (j.get("label") or "").lower()]   # noqa: E731
        confs = [c for _, c in swept()]
        check("TC-EMF-0455", sorted(c["quiet_in"] for c in confs) == [1.5, 3] and all(c["edition"] == "F" for c in confs) and "Ember SL" not in text and "Ember EMA" not in text and "Lot compounding" not in text and pg.errors == [],
              "a sweep of one of Ember's settings stages one run a value; the older rules' settings are not offered", (confs, pg.errors))
        shot(pg, "sweep-1440-dark")
        dte = pg.locator("button", has_text="DTE × lots (0 = skip)")     # by its text: the first button of the row is named after the whole row
        if dte.count():
            dte.click()
            pg.get_by_placeholder("OFF, 0:0", exact=False).fill("OFF, 0:2+3:0")
            pg.get_by_role("button", name="Enqueue 2", exact=True).click()
            end = time.time() + 8
            while time.time() < end and len(swept()) < 4:
                time.sleep(.2)
        more = [c for l, c in swept() if "DTE×2" in l or "dteOFF" in l]
        check("TC-EMF-0455", dte.count() == 1 and sorted(json.dumps(c["dte_lot_mult"]) for c in more) == ['{"0": 2, "3": 0}', "{}"] and all(c["edition"] == "F" and c["quiet_in"] == 2 for c in more),
              "DTE × lots is swept as Velvet's and Timberwolf's is: OFF, or pairs joined by +", (dte.count(), more))
        pg.context.close()

        print("The note on how far the option chain is stored")
        pg = open_page(b)
        pg.route("**/api/backtest/coverage*", lambda r: r.fulfill(json={"underlying": "NIFTY", "available": True, "date_from": "2020-08-03", "date_to": "2026-12-24", "full_chain_to": "2026-08-31", "seam_ok": False, "candles": 1, "recorded_from": None}))
        pg.reload()
        note = {}
        for sid in ("EMC V1", "VET V1"):
            pg.get_by_role("button", name=re.compile(f"^{sid}")).first.click(timeout=15000)
            dates(pg, "2026-01-01", "2026-12-24")
            pg.wait_for_timeout(400)
            note[sid] = "option chain ends on" in body(pg)
        check("TC-EMF-0459", note == {"EMC V1": False, "VET V1": True} and pg.errors == [], "the note that later sessions need the recorder's data is not shown for Ember, which finds its days by itself and says after a run which were missing; Velvet still has it", (note, pg.errors))
        pg.context.close()

        print("What this browser kept from the older form")
        pg = open_page(b, stored=("scalp_backtest_emc_v1", {"ed": "E", "fast": 7, "slow": 20, "lots": 4, "sl": 31, "dteMult": "0:3"}))
        check("TC-EMF-0452", chip(pg).inner_text() == "The standard settings" and field(pg, "Lots").input_value() == "10" and field(pg, "DTE × lots (0 = skip)").input_value() == "" and pg.errors == [], "is left alone: the page opens on Edition F's own rules", said(pg))
        field(pg, "Lots").fill("4")
        pg.reload()
        pg.get_by_role("button", name=re.compile("^EMC V1")).click(timeout=15000)
        check("TC-EMF-0452", field(pg, "Lots").input_value() == "4" and json.loads(pg.evaluate("localStorage.getItem('scalp_backtest_emc_v1')"))["slow"] == 20, "and what is set on the new form is there again after a reload")
        pg.context.close()

        print("Widths, themes and the standard licence")
        for w, theme in ((1440, "light"), (1100, "dark"), (1100, "light"), (390, "dark"), (390, "light")):
            pg = open_page(b, w, 900, theme)
            tab(pg, "Compare Runs")
            pg.get_by_role("row", name=re.compile("Jan 2026")).get_by_role("button", name="Open", exact=True).last.click()
            pg.locator("[data-ember-by-way]").wait_for(timeout=8000)
            pg.wait_for_timeout(400)
            over, small = [x for s in ("[data-ember-form]", "[data-ember-by-way]", "[data-ember-by-index]", "[data-ember-by-left]", "[data-ember-by-year]") for x in pg.evaluate(OVER, s)], pg.evaluate(SMALL, "[data-ember-form]")
            chips = pg.evaluate(CHIPS)
            check("TC-EMF-0453", over == [] and small == [] and chips == [] and pg.errors == [], f"{w} px, {theme}: the form, the settings and the tables of a run stay on the page, no letters under 11 px in the form", (over[:5], small[:5], chips[:5], pg.errors))
            cols, cut, edge = pg.evaluate(COLUMNS), pg.evaluate(CUT), pg.evaluate("document.querySelector('[data-ember-by-way]').getBoundingClientRect().right")
            check("TC-EMF-0458", len(cols[0]) == 6 and (cols == [cols[0]] * 4 if w > 390 else all(c[3] <= edge for c in cols)) and cut == [],
                  f"{w} px, {theme}: " + ("the columns of the four tables stand under each other" if w > 390 else "the net of every line is in view without scrolling sideways") + ", and every word and amount fits into its column", (cols, edge, cut[:8]))
            shot(pg, f"page-{w}-{theme}")
            pg.context.close()
        for w in (1440, 1100, 390):
            pg = open_page(b, w, 900, level="user")
            pg.wait_for_function("/Dashboard/.test(document.body.innerText) && !/loading app/.test(document.body.innerText)", timeout=30000)   # the page itself, not the start screen
            pg.wait_for_timeout(500)
            text = body(pg)
            check("TC-EMF-0454", pg.get_by_role("button", name=re.compile("^EMC V1")).count() == 0 and form(pg).count() == 0 and not re.search("Morning put|expiry day|standard settings|Trap", text),
                  f"{w} px: a standard licence gets no Backtest page, so no form and no rule of Ember", text[:600])
            shot(pg, f"standard-{w}")
            pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(sorted(set(fails)))}" if fails else ""))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
