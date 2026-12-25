"""
test_ui_backup.py — BACKUPS_20261224 (TD-344): the Backup card on Connections, in a real browser on the BUILT frontend
with the REAL /api/backup routes and a throw-away data folder with made-up trades. Like test_ui_car.py it has a port of
its own and may run while Scalp is open: the running app is never reached.

    cd frontend && CI=false npm run build
    PYTHONPATH=../backend python3 uitest/test_ui_backup.py [--shots FOLDER]   [CHROME=/path/to/chrome]
"""
import json
import os
import socket
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_server as U                                                  # noqa: E402
from app.api import backup_routes                                      # noqa: E402
from app.services import data_backup as B                              # noqa: E402
from app.utils import market_hours as MH                               # noqa: E402

n = len(U.app.router.routes)
U.app.include_router(backup_routes.router)                             # ahead of the server's catch-all answers
U.app.router.routes[:] = U.app.router.routes[n:] + U.app.router.routes[:n]

ROOT = Path(tempfile.mkdtemp(prefix="uitest_backup_"))
HOME, CLOUD = ROOT / ".scalp-app", ROOT / "Mobile Documents" / "com~apple~CloudDocs"
CLOUD.mkdir(parents=True)
(HOME / "data").mkdir(parents=True)
c = sqlite3.connect(HOME / "data" / "app.db")
c.execute("CREATE TABLE trades (id INTEGER PRIMARY KEY, v TEXT)")
c.executemany("INSERT INTO trades (v) VALUES (?)", [(os.urandom(300).hex(),) for _ in range(3000)])
c.commit(); c.close()
NOW, TOLD = [None], []
B.app_home, B._now, B._tell, B._audit = (lambda: HOME), (lambda: NOW[0]), TOLD.append, (lambda m: None)
B._host = lambda: "Demo-Mac"
B._tilde = lambda p: str(p).replace(str(ROOT), "~")
B.places = lambda: [{"label": "iCloud Drive", "path": str(CLOUD)}]


def at(day, hm):
    NOW[0] = MH.IST.localize(datetime.fromisoformat(f"{day} {hm}:00"))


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
CARD = "[data-testid=backup-card]"


def check(tc, cond, msg, d=""):
    N[0] += 1
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + ("" if cond else f"  [{str(d)[:400]}]"))
    if not cond:
        fails.append(tc)


def page(b, w, h, theme="dark", admin=False):
    SET.write_text(json.dumps({"theme": theme}))
    U.LICENSE.update(ui_level="admin" if admin else "user")
    ctx = b.new_context(viewport={"width": w, "height": h}, timezone_id="Asia/Kolkata", device_scale_factor=2)
    pg = ctx.new_page()
    pg.goto(f"http://preview.test:{PORT}/#/connections", wait_until="domcontentloaded")
    pg.wait_for_selector("nav a", timeout=30000)
    pg.wait_for_timeout(900)
    return pg


def text(pg):
    return pg.inner_text(CARD) if pg.query_selector(CARD) else ""


def second(pg):                                                        # ── UI_ONE_LOOK_20261225 ── the word of the second copy's row
    return pg.inner_text(f"{CARD} [data-testid=backup-second] [data-testid=conn-state]")


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.locator(CARD).scroll_into_view_if_needed()
        pg.wait_for_timeout(200)
        pg.screenshot(path=os.path.join(SHOTS, f"backups-{name}.png"))


FIT = """s => { const e = document.querySelector(s); const r = e.getBoundingClientRect(); return { l: r.left, r: r.right, w: innerWidth,
  page: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  out: [...e.querySelectorAll('*')].filter(x => { const q = x.getBoundingClientRect(); return q.width && (q.right > r.right + 0.5 || q.left < r.left - 0.5); }).length }; }"""

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox",
        f"--host-resolver-rules=MAP preview.test:47321 127.0.0.1:{PORT}, MAP preview.test 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])

    at("2026-12-24", "16:30")
    pg = page(b, 1440, 1000)
    t = text(pg)
    check("TC-BKUP-0050", "No backup yet" in t and "Back up now" in t and "Off" in t, "a normal user sees the card: no backup yet, second copy off", t)
    shot(pg, "1440-dark-none")
    pg.click(f"{CARD} button:has-text('Back up now')")
    pg.wait_for_function(f"document.querySelector('{CARD}').innerText.includes('Last good backup')", timeout=20000)
    t = text(pg)
    check("TC-BKUP-0051", "Backed up" in t and "16:30" in t and "MB" in t and (B.folder() / "scalp-backup-2026-12-24.tar.gz").exists(),
          "Back up now makes one; the card shows the time and the size when it is done, without a reload", t)
    pg.click(f"{CARD} button:has-text('Choose a folder')")
    pg.fill(f"{CARD} input", str(ROOT / "nope"))
    pg.click(f"{CARD} button:has-text('Use this folder')")
    pg.wait_for_selector(f"{CARD} >> text=no such folder")
    bad = text(pg)
    pg.click(f"{CARD} button:has-text('iCloud Drive')")
    shot(pg, "1440-dark-choose")
    pg.click(f"{CARD} button:has-text('Use this folder')")
    pg.wait_for_selector(f"{CARD} >> text=Turn off")
    on = text(pg)
    check("TC-BKUP-0052", "no such folder" in bad and second(pg) == "On" and "Demo-Mac" in on and "The next backup is copied there" in on and B.second_dir() == str(CLOUD),
          "a second folder: a wrong path says why; iCloud Drive is offered and picking it switches the copy on", (bad, on))
    pg.click(f"{CARD} button:has-text('Back up now')")
    pg.wait_for_selector(f"{CARD} >> text=Last copied")
    shot(pg, "1440-dark-on")
    pg.context.close()

    at("2026-12-28", "11:00")
    pg = page(b, 1440, 1000, "light", admin=True)
    t = text(pg)
    check("TC-BKUP-0053", "No good backup for over 3 days" in t and "Not from 9 AM to 4 PM on a trading day" in t
          and pg.is_disabled(f"{CARD} button:has-text('Back up now')"), "in market hours the button is off and the reason is written beside it; an old backup is shown in red", t)
    shot(pg, "1440-light-overdue")
    pg.context.close()

    B._update(**{"try": {"ok": False, "at": datetime(2026, 12, 28, 12, 31).timestamp(), "message": "the disk has 2.1 GB free, and a backup must leave at least 3 GB. Free some space"},
                 "second": {"ok_at": datetime(2026, 12, 24, 11, 0).timestamp(), "message": "the folder is not there. Is the disk connected, or the cloud app running?"}})
    at("2026-12-28", "18:05")
    for theme in ("dark", "light"):
        pg = page(b, 390, 844, theme)
        t, f = text(pg), pg.evaluate(FIT, CARD)
        check("TC-BKUP-0054", "The last try did not work" in t and "Not copied: the folder is not there" in t and f["page"] <= 0 and f["out"] == 0 and f["l"] >= 0 and f["r"] <= f["w"],
              f"phone, {theme}: the reasons are written out and nothing is wider than the screen", (f, t))
        shot(pg, f"390-{theme}")
        pg.click(f"{CARD} button:has-text('Change folder')")
        pg.wait_for_selector(f"{CARD} button:has-text('iCloud Drive')")
        f = pg.evaluate(FIT, CARD)
        check("TC-BKUP-0054", f["page"] <= 0 and f["out"] == 0, f"phone, {theme}: the folder choice fits too", f)
        shot(pg, f"390-{theme}-choose")
        pg.click(f"{CARD} button:has-text('Cancel')")
        if theme == "light":
            pg.click(f"{CARD} button:has-text('Turn off')")
            pg.wait_for_selector(f"{CARD} >> text=Choose a folder")
            check("TC-BKUP-0055", B.second_dir() == "" and second(pg) == "Off", "Turn off stops the second copy", text(pg))
        pg.context.close()

    os.environ["SCALP_SUPERVISED"] = "systemd"
    pg = page(b, 1440, 1000)
    check("TC-BKUP-0056", not pg.query_selector(CARD) and "Zerodha" in pg.inner_text("body"), "on a VPS there is no Backup card; the rest of the page is as before")
    del os.environ["SCALP_SUPERVISED"]
    b.close()

print(f"\n{N[0] - len(fails)}/{N[0]} checks passed")
sys.exit(1 if fails else 0)
