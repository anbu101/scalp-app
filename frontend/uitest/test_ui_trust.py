"""
test_ui_trust.py — ENTRY_ON_TIME_20270101 (TD-298): Analytics, Trust: what the legs on another strike were. Real browser, BUILT
frontend; the answers of the backend are fixed here. It may run while Scalp is open: the page is served on a port of its own.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_trust.py [--shots FOLDER, or SHOTS=FOLDER]   [CHROME=/path/to/chrome]
"""
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
SHOTS = os.environ.get("SHOTS") or (sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else "")
CHROME = os.environ.get("CHROME") or next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",) if os.path.exists(c)), None)
fails, N = [], [0]
SV = {"value": 0.12, "lo": -0.3, "hi": 0.5, "n": 40, "sessions": 9, "read": "within the plan"}
LINES = ("missed", "extra", "contract", "timing", "human", "ops", "entry_px", "exit_px", "trigger_px", "path", "wing", "charges")
GV = lambda c: {**dict.fromkeys(LINES, 0), "contract": c, "live_net": 1200, "bt_net": 900, "G": 300, "G_per_lot_session": 33, "G_lo": -50, "G_hi": 120, "sessions": 9}      # noqa: E731
VIEWS = lambda x: {"ALL": x, "EXCL_KILL": x, "CLEAN": x}                # noqa: E731
OS = lambda n, r, t=0, tr=0, b=0, br=0: {"n": n, "rs": r, "ties": t, "ties_rs": tr, "blocked": b, "blocked_rs": br}      # noqa: E731
OTHER = {"IC_V4": VIEWS(OS(9, -13.65, 7, -117.65, 1, 695.5)), "TSG_V2": {"ALL": OS(7, 620.75, 7, 620.75), "CLEAN": OS(1, 396.5, 1, 396.5)}, "VET_V1": {"ALL": OS(1, 1456)}}
SUMMARY = lambda other: {"S": {s: VIEWS({"S": SV, "W": {"value": 0.05, "n": 12}}) for s in ("IC_V4", "TSG_V2", "VET_V1")},      # noqa: E731
                         "G": {s: VIEWS(GV(c)) for s, c in (("IC_V4", -13.65), ("TSG_V2", 620.75), ("VET_V1", 1456))}, "S_split": {}, "checks": {}, **({"other_strike": OTHER} if other else {})}


def check(tc, ok, name, note=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  — {str(note)[:600]}" if note and not ok else ""))
    if not ok:
        fails.append(tc)


def open_page(b, w, h, theme, other=True, level="admin"):
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata")
    pg = ctx.new_page()
    pg.set_default_timeout(8000)
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.add_init_script(f"localStorage.setItem('scalp.theme', '{theme}');")
    pg.route("**/system/license", lambda r: r.fulfill(json=dict(U.LICENSE, status="VALID", valid=True, ui_level=level)))
    pg.route("**/api/app/settings", lambda r: r.fulfill(json={"theme": theme, "settings": {}}))
    pg.route("**/api/trust/summary", lambda r: r.fulfill(json={"ok": True, "running": False, "last_failed": None, "sources": [
        {"source": "vps", "label": "Dhivakar VPS", "d_from": "2026-12-16", "d_to": "2027-01-01", "ran_at": 1798803600, "notes": [], "summary": SUMMARY(other)}]}))
    pg.route("**/api/trust/marks", lambda r: r.fulfill(json={"ok": True, "marks": [], "calendar": []}))
    pg.goto("http://preview.test:47321/#/analytics")
    return pg


def main():
    from playwright.sync_api import sync_playwright
    U.start(PORT)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
            f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        for w, h, theme in ((1440, 1000, "dark"), (1100, 900, "light"), (390, 844, "dark")):
            pg = open_page(b, w, h, theme)
            pg.get_by_text("Trust", exact=True).first.click(timeout=15000)
            line = pg.get_by_text("Other strike. ")
            line.wait_for()
            t = " ".join(line.inner_text().split())
            check("TC-TRUST-0138", "Icefield IC V4, 9 legs: 7 ties at the cap (−₹118), 1 because the backtest's strike was not free on the account (₹696), 1 not explained (−₹592)." in t
                  and "Tigris 2 TSG V2, 1 leg: 1 tie at the cap (₹397)." in t and "Velvet" not in t,
                  f"{w}px, clean sessions: what the legs on another strike were, in plain words; the parts add up to the cell above", t)
            box = line.bounding_box()
            check("TC-TRUST-0138", box["x"] >= 0 and box["x"] + box["width"] <= w + 1 and not pg.errors, f"{w}px: the line stays inside the page, no error", (box, pg.errors))
            pg.get_by_label("View").select_option("ALL")
            t = " ".join(line.inner_text().split())
            check("TC-TRUST-0139", "Tigris 2 TSG V2, 7 legs: 7 ties at the cap (₹621)." in t and "Velvet" not in t,
                  f"{w}px, all sessions: the line follows the chosen view; a strategy of which nothing can be told is left out", t)
            if SHOTS:
                os.makedirs(SHOTS, exist_ok=True)
                pg.screenshot(path=os.path.join(SHOTS, f"trust-{w}-{theme}.png"), full_page=True)
            pg.context.close()
        pg = open_page(b, 1440, 1000, "dark", other=False)
        pg.get_by_text("Trust", exact=True).first.click(timeout=15000)
        pg.get_by_text("Where the gap comes from").wait_for()
        check("TC-TRUST-0140", pg.get_by_text("Other strike. ").count() == 0 and pg.get_by_text("Other strike", exact=True).count() == 1 and not pg.errors, "a run stored before this change: the page is as before", pg.errors)
        pg.context.close()
        pg = open_page(b, 1440, 1000, "dark", level="user")
        pg.wait_for_timeout(1500)
        check("TC-TRUST-0140", pg.get_by_text("Backtest trust").count() == 0 and pg.get_by_text("Trust", exact=True).count() == 0, "a standard licence has no Trust tab")
        pg.context.close()
        b.close()
    print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed")
    sys.exit(1 if fails else 0)


main()
