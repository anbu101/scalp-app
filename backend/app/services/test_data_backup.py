#!/usr/bin/env python3
# backend/app/services/test_data_backup.py — ── BACKUPS_20261224 ── (TD-344) TC-BKUP-0020…0047, 0071…0075, 0077…0086
#
# This computer's own daily backup: what goes in and what never does, when it runs, the checks before an old one is
# removed, the alerts, the second folder, and a real restore into another empty folder with the row counts compared.
# Throw-away folder; no network; no broker; the alert functions are replaced. No TestClient (Build-Mac rule).
#
#   python3 scripts/run_suites.py backend/app/services/test_data_backup.py
import errno
import io
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import types
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath, PureWindowsPath

ROOT = Path(tempfile.mkdtemp(prefix="data_backup_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED", "OneDrive"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "backend"))

from fastapi import HTTPException  # noqa: E402

from app.api import backup_routes as RT  # noqa: E402
from app.services import data_backup as B  # noqa: E402
from app.utils import market_hours as MH  # noqa: E402

FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(tc)
        print(f"  FAIL {tc} {name}  -> {str(detail)[:600]}")


HOME = ROOT / "app"                       # stands for ~/.scalp-app
TOLD, NOW, FREE = [], [None], [500 * 1024 ** 3]
B.app_home = lambda: HOME
real_tell, B._tell = B._tell, TOLD.append
B._audit = lambda m: None
B._now = lambda: NOW[0]
B._free = lambda p: FREE[0]


def at(day, hm):
    NOW[0] = MH.IST.localize(datetime.fromisoformat(f"{day} {hm}:00"))
    return NOW[0]


def age(p, when):
    os.utime(p, (when.timestamp(), when.timestamp()))


def names(arc):
    with tarfile.open(arc) as t:
        return {m.name[len(".scalp-app/"):]: t.extractfile(m).read() for m in t if m.isfile()}


def db(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA wal_autocheckpoint=0")
    for t, n in rows.items():
        c.execute(f'CREATE TABLE IF NOT EXISTS "{t}" (id INTEGER PRIMARY KEY, v TEXT)')
        c.executemany(f'INSERT INTO "{t}" (v) VALUES (?)', [(f"{t}-{i}",) for i in range(n)])
    return c


FILES = {
    # kept
    "state/TMA_V2.json": '{"open": true}', "state/TSG_V2_session.json": "{}", "strategies/IC_V4.json": '{"lots": 3}',
    "app_settings.json": '{"theme": "dark"}', "global_config.json": "{}", "strategy_config.json": "{}", "VERSION": "v",
    "exports/picks/2026-12-23.jsonl": "{}", "trade_intents/kill.json": "{}", "risk/gap_risk.json": "{}",
    # never: logins, tokens, keys
    "zerodha/credentials.json": "PRIVATE", "zerodha/access_token.json": "PRIVATE", "angelone/credentials.json": "PRIVATE",
    "relay_config.json": "PRIVATE", "relay_config.json.bak-1": "PRIVATE", "telegram_config.json": "PRIVATE",
    "state/dhan_creds.json": "PRIVATE", "state/ai_settings.json": "PRIVATE", "state/fleet_view_session.json": "PRIVATE",
    "config/tvx_v1.json": "PRIVATE", "license/license_key.txt": "PRIVATE", "license/token.jwt": "PRIVATE",
    "state/old/zerodha/x.json": "PRIVATE",
    # never: big, old or this machine's own
    "state/instruments_history/2026-12-23.csv": "BIG", "state/instruments.csv": "BIG", "data/app.db.bak-X": "BIG",
    "logs/app.log": "BIG", "backtest/NIFTY.db": "BIG", "tma2_capture/a.parquet": "BIG", "trust/x.json": "BIG",
    "state/instance_id": "BIG", "patch_backups/x": "BIG", "telegram_chat_history.json": "BIG",
}
for k, v in FILES.items():
    (HOME / k).parent.mkdir(parents=True, exist_ok=True)
    (HOME / k).write_text(v)
KEPT = {k for k, v in FILES.items() if v not in ("PRIVATE", "BIG")}
TRADES = {"trades": 700, "scalp_v3_trades": 90, "market_timeline": 4000, "ha_candles": 900, "futures_candles": 900}
live = db(HOME / "data" / "app.db", TRADES)                    # stays open with an un-merged -wal, like the running app
db(HOME / "slippage" / "slippage.db", {"orders": 55}).close()
WANT_ROWS = {"trades": 700, "scalp_v3_trades": 90, "market_timeline": 0, "ha_candles": 0, "futures_candles": 0}

# ── 0020…0023 the backup itself ──────────────────────────────────────
at("2026-12-24", "16:05")                                      # a Thursday, trading day
wal_there = (HOME / "data" / "app.db-wal").stat().st_size > 0
r = B.run()
arc = B.folder() / "scalp-backup-2026-12-24.tar.gz"
got = names(arc)
x = ROOT / "x"; x.mkdir()
(x / "app.db").write_bytes(got["data/app.db"])
check("TC-BKUP-0020", "the backup holds every trade, those still in the database's write-ahead file included, while the "
      "app has the database open; the candle tables are there but empty (the app fetches them again)",
      r["ok"] and wal_there and B.row_counts(x / "app.db") == WANT_ROWS, (r, B.row_counts(x / "app.db")))
check("TC-BKUP-0021", "strategy settings, positions, app settings and the slippage database are in it",
      KEPT | {"data/app.db", "slippage/slippage.db", "backup-info.json"} == set(got)
      and got["strategies/IC_V4.json"] == b'{"lots": 3}', sorted(set(got) ^ KEPT))
check("TC-BKUP-0022", "no login, token, API key or licence, at any depth, and no log, recording, backtest database, "
      "contract list or old copy", not [k for k, v in got.items() if b"PRIVATE" in v or b"BIG" in v], sorted(got))
check("TC-BKUP-0023", "the app's own database is not changed by it, and still holds its candles",
      B.row_counts(HOME / "data" / "app.db") == TRADES)
# A plain open()+close() of app.db inside the app would drop every lock SQLite holds on it in this process, and another
# program could then remove the write-ahead file under the running app. (HOME2: nothing above has touched its file.)
HOME2 = ROOT / "app2"
c2 = db(HOME2 / "data" / "app.db", {"trades": 40})
(HOME2 / "data" / "empty.db").write_bytes(b"")
B.app_home = lambda: HOME2
r2 = B.run()
B.app_home = lambda: HOME
size = (HOME2 / "data" / "app.db-wal").stat().st_size
subprocess.run([sys.executable, "-c", "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('SELECT COUNT(*) FROM trades').fetchone(); c.close()",
                str(HOME2 / "data" / "app.db")], check=True)
wal2 = HOME2 / "data" / "app.db-wal"
check("TC-BKUP-0046", "the app's own locks on its database survive a backup: another program that opens and closes the file "
      "cannot remove the write-ahead file under the running app", r2["ok"] and wal2.exists() and wal2.stat().st_size == size > 0,
      (r2, wal2.exists()))
c2.close()
mode = (oct(B.folder().stat().st_mode & 0o777), oct(arc.stat().st_mode & 0o777))
check("TC-BKUP-0024", "only this user can open the folder and the file; nothing half-made is left behind; the file "
      "does not name the user", (os.name == "nt" or mode == ("0o700", "0o600"))
      and sorted(p.name for p in B.folder().iterdir()) == ["scalp-backup-2026-12-24.tar.gz", "state.json"]
      and not [m for m in tarfile.open(arc) if m.uname or m.gname or m.uid], (mode, os.listdir(B.folder())))

# ── 0025 the app keeps writing while the backup runs ──
stop, wrote, slowest, werr = threading.Event(), [0], [0.0], []


def writer():
    c = sqlite3.connect(HOME / "data" / "app.db", timeout=0, isolation_level=None)   # timeout 0: any wait is an error
    while not stop.is_set():
        try:
            c.execute("INSERT INTO trades (v) VALUES ('during')")
            wrote[0] += 1
        except Exception as e:
            werr.append(repr(e))
        time.sleep(0.002)
    c.close()


th = threading.Thread(target=writer); th.start()
while not wrote[0] and not werr:
    time.sleep(0.01)
before = wrote[0]
r = B.run()
during = wrote[0] - before
stop.set(); th.join()
n_in = json.loads(names(arc)["backup-info.json"])["databases"]["data/app.db"]["trades"]
check("TC-BKUP-0025", "trades can be written all through a backup (never 'database is locked'), and the copy is one "
      "consistent moment", r["ok"] and during > 0 and not werr and 700 < n_in <= 700 + wrote[0], (during, werr[:2], n_in))
live.execute("DELETE FROM trades WHERE v='during'")

# ── 0026 / 0027 when ─────────────────────────────────────────────────
STARTED = []
real_start = B.start
B.start = lambda: STARTED.append(NOW[0].strftime("%d %H:%M"))


def looks(day, *times):
    out = []
    for hm in times:
        at(day, hm)
        n = len(STARTED)
        res = B.backup_job()
        out.append((hm, res, len(STARTED) > n))
    return [hm for hm, _res, s in out if s]


age(arc, at("2026-12-23", "16:02"))
a = looks("2026-12-24", "08:20")                               # yesterday evening's is there: nothing to do
b = looks("2026-12-24", "09:00", "09:15", "12:00", "15:45", "15:59", "16:00")
age(arc, at("2026-12-24", "16:01"))
c_ = looks("2026-12-24", "16:10", "22:00")
d = looks("2026-12-25", "10:00", "16:00")                      # Christmas: no trading, the next one is due at 16:00
age(arc, at("2026-12-23", "16:02"))
e = looks("2026-12-25", "10:00")                               # not made yesterday: at the next start, holiday morning
f = looks("2026-12-28", "08:40", "09:05")                      # Monday, before the market opens
check("TC-BKUP-0026", "made once a day, at the first look after 16:00; when the app was closed then, at the next start, "
      "but never from 09:00 to 16:00 on a trading day", (a, b, c_, d, e, f) == ([], ["16:00"], [], ["16:00"], ["10:00"], ["08:40"]),
      (a, b, c_, d, e, f))
B.start = real_start
refused = []
for hm in ("09:00", "09:15", "15:44", "15:59"):
    at("2026-12-24", hm)
    for fn in (B.run, B.start, RT.run_now):
        try:
            fn()
        except B.NotNow as ex:
            refused.append(str(ex))
        except HTTPException as ex:
            refused.append(ex.status_code)
check("TC-BKUP-0027", "Back up now is refused in market hours too, with a plain reason (409)",
      len(refused) == 12 and refused.count(409) == 4 and "Backups wait until 4:00 PM on a trading day" in refused, refused)

# ── 0028 on its own thread ──
at("2026-12-25", "10:00")
gate, real_make = threading.Event(), B.make_backup
B.make_backup = lambda: (gate.wait(20), real_make())[1]
res = B.backup_job()                                           # returns while the backup is still held at the gate
held, snap = B.busy() or threading.active_count() > 1, None
for _ in range(500):
    if B.busy():
        break
    time.sleep(0.01)
snap = B.snapshot()
second = None
try:
    B.run()
except B.NotNow as ex:
    second = str(ex)
gate.set()
for _ in range(2000):
    if not B.busy():
        break
    time.sleep(0.01)
B.make_backup = real_make
check("TC-BKUP-0028", "the scheduler's look returns at once and the work has its own thread; a second backup cannot "
      "start beside it; the page says it is running", res == "started" and held and snap["running"] and second == "A backup is already running"
      and not B.snapshot()["running"] and (B.folder() / "scalp-backup-2026-12-25.tar.gz").exists(), (res, snap, second))

# ── 0029…0031 nothing good is lost ───────────────────────────────────
for p in B.archives():
    p.unlink()
good_bytes = None
for i in range(17):
    day = datetime(2026, 12, 5) + timedelta(days=i)
    at(day.date().isoformat(), "18:00")
    B.run()
have = [p.name for p in B.archives()]
check("TC-BKUP-0029", "the newest 14 days are kept", len(have) == 14 and have[0].endswith("2026-12-21.tar.gz")
      and have[-1].endswith("2026-12-08.tar.gz"), have)
at("2026-12-22", "18:00")
real_copy = B.copy_db


def damaged(src, dst):                                         # the copy loses rows on its way into the file
    real_copy(src, dst)
    if src.name == "app.db":
        c = sqlite3.connect(dst); n_[0] += 1
        c.execute("DELETE FROM trades WHERE id > 10"); c.commit(); c.close()


n_ = [0]
real_counts = B.row_counts
B.copy_db = damaged
B.row_counts = lambda p: dict(real_counts(p), **({"trades": 700} if "trades" in real_counts(p) else {}))
r = B.run()
B.copy_db, B.row_counts = real_copy, real_counts
check("TC-BKUP-0030", "a new backup that does not read back whole is thrown away: no file for today, all 14 earlier ones "
      "still there, the user told at once", not r["ok"] and n_[0] == 1 and [p.name for p in B.archives()] == have
      and len(TOLD) == 1 and "earlier backups are kept" in TOLD[0], (r, TOLD, len(B.archives())))
TOLD.clear(); B._update(alerted={})
bad = ROOT / "bad"
shutil.copytree(HOME / "strategies", bad / "strategies")
(bad / "data").mkdir()
raw = bytearray((x / "app.db").read_bytes())
raw[4096:4096 * 3] = b"\x5a" * 8192
(bad / "data" / "app.db").write_bytes(raw)
B.app_home = lambda: bad
r = B.run()
B.app_home = lambda: HOME
check("TC-BKUP-0031", "a damaged trade database is reported at once instead of being backed up as if it were good",
      not r["ok"] and len(TOLD) == 1 and "trade" in TOLD[0] and not B.archives(bad / "backups"), (r, TOLD))
TOLD.clear()

# ── 0032 disk ──
FREE[0] = 3 * 1024 ** 3 + 1000                                 # 3 GB and a little: the backup would eat into it
at("2026-12-22", "18:00")
r1 = B.run()
at("2026-12-22", "19:30")
B.run()
one = list(TOLD)
at("2026-12-26", "18:00")
B.run()
n_later = len(TOLD)
FREE[0] = 500 * 1024 ** 3
check("TC-BKUP-0032", "a backup that would leave less than 3 GB free is not made; one alert says so (again only after 3 "
      "days), and the earlier backups stay", not r1["ok"] and "3 GB" in r1["message"] and len(one) == 1 and n_later > 1
      and [p.name for p in B.archives()] == have, (r1, one, n_later))
at("2026-12-26", "18:30")
cool = B.backup_job()
at("2026-12-26", "19:05")
B.start = lambda: STARTED.append("retry")
again = B.backup_job()
B.start = real_start
check("TC-BKUP-0033", "after a failed try it waits an hour before the next one", (cool, again) == ("waiting", "started"), (cool, again))
TOLD.clear()

# ── 0034 / 0035 three days without ───────────────────────────────────
def fresh(last_good_at, **state):
    for p in B.archives()[1:]:
        p.unlink()
    age(B.archives()[0], last_good_at)
    B._write("state.json", state)
    TOLD.clear()


fresh(at("2026-12-24", "16:05"))
B.start = lambda: None                                         # the tries are not the subject here
at("2026-12-29", "09:20"); B.backup_job()                      # a long weekend with the computer off
off = list(TOLD)
at("2026-12-29", "15:55"); B.backup_job()
fresh(at("2026-12-24", "16:05"))
for day, hm in (("2026-12-28", "10:00"), ("2026-12-29", "10:00"), ("2026-12-30", "10:00"), ("2026-12-30", "10:10"), ("2026-12-31", "10:00")):
    at(day, hm); B.backup_job()                                # opened only in market hours
three = list(TOLD)
snap = B.snapshot()
fresh(at("2026-12-24", "16:05"), **{"try": {"ok": False, "at": at("2026-12-26", "10:00").timestamp(), "message": "no space"}})
at("2026-12-26", "10:10"); B.backup_job(); early = list(TOLD)
at("2026-12-28", "10:00"); B.backup_job(); failed = list(TOLD)
B.start = real_start
check("TC-BKUP-0034", "3 days without a good backup: one alert with the date of the last one and what to do, when the app "
      "had its chance (open on 3 days, or a try failed); a long weekend with the computer off raises none",
      not off and len(three) == 1 and "24 Dec, 4:05 PM" in three[0] and "Back up now" in three[0] and snap["overdue"]
      and not early and len(failed) == 1 and "no space" in failed[0], (off, three, early, failed))
at("2026-12-28", "16:01"); r = B.run()
check("TC-BKUP-0035", "a good backup clears it", r["ok"] and not B.snapshot()["overdue"] and B._read("state.json")["alerted"] == {}
      and B.snapshot()["error"] is None, B.snapshot())
TOLD.clear()

# ── 0036…0038 the second folder ──────────────────────────────────────
at("2026-12-28", "17:00")
cloud = ROOT / "Cloud Drive"; cloud.mkdir()
B.run()
nothing = B.snapshot()["second"] is None and not list(cloud.iterdir())
rej = {}
for bad_dir in ("Documents", "/", str(ROOT / "nope"), str(HOME), str(HOME / "state"), "x" * 2000, str(HOME / "VERSION")):
    try:
        RT.settings({"second_dir": bad_dir}); rej[bad_dir[:30]] = "accepted"
    except HTTPException as ex:
        rej[bad_dir[:30]] = ex.status_code
check("TC-BKUP-0036", "the second copy is off until a folder is chosen; a path that is not whole, does not exist, is a file "
      "or lies inside the app's own data is refused (400) and nothing is changed",
      nothing and set(rej.values()) == {400} and B.second_dir() == "", (nothing, rej))
RT.settings({"second_dir": str(cloud)})
for i in range(16):
    day = (datetime(2027, 1, 1) + timedelta(days=i)).date().isoformat()
    at(day, "18:00"); B.run()
    if i == 5:
        B._host = lambda: "Renamed-Mac-2"                      # a Mac renames itself on some networks
sec = B._second_folder(str(cloud))
theirs, ours = sorted(p.name for p in sec.iterdir()), sorted(p.name for p in B.archives())
s1 = B.snapshot()["second"]
check("TC-BKUP-0037", "with a folder chosen, every backup is copied there whole into one folder for this computer (also when "
      "the computer's name changes), 14 are kept, nothing half-copied; no login in it either", theirs == ours and len(theirs) == 14 and len(list(sec.parent.iterdir())) == 1 and (sec / theirs[-1]).read_bytes() == B.archives()[0].read_bytes()
      and s1["ok_at"] and not s1["message"] and not [k for k, v in names(sec / theirs[-1]).items() if b"PRIVATE" in v],
      (theirs, s1))
shutil.move(str(cloud), str(ROOT / "unplugged"))
at("2027-01-17", "18:00"); r = B.run()
s2 = B.snapshot()
t1 = len(TOLD)
at("2027-01-20", "18:30"); B.run()
check("TC-BKUP-0038", "the second folder gone (disk unplugged): this computer's backup is still made, the page says why, "
      "an alert follows after 3 days, and no folder is created in its place",
      r["ok"] and "not there" in s2["second"]["message"] and t1 == 0 and len(TOLD) == 1 and "second copy" in TOLD[0]
      and not cloud.exists(), (r, s2["second"], TOLD))
RT.settings({"second_dir": ""})
off_again = B.snapshot()["second"] is None
TOLD.clear()

# ── 0039 broken small files, VPS ─────────────────────────────────────
for nm in ("state.json", "settings.json"):
    (B.folder() / nm).write_text("{broken")
s3 = B.snapshot()
(B.folder() / "state.json").write_text('{"try": 5, "days": "x", "alerted": [], "second": 1, "last": 2}')
(B.folder() / "settings.json").write_text('{"second_dir": 7}')
s4, j4 = B.snapshot(), B.backup_job()
at("2027-01-21", "18:00"); r = B.run()
check("TC-BKUP-0039", "a damaged settings or state file never stops the backup or the page", off_again and s3["supported"] and s3["last"]
      and s4["second"] is None and j4 != "error" and r["ok"], (s3, s4, j4, r))
os.environ["SCALP_SUPERVISED"] = "systemd"
vps = (B.backup_job(), RT.status())
try:
    RT.run_now(); code = 0
except HTTPException as ex:
    code = ex.status_code
del os.environ["SCALP_SUPERVISED"]
check("TC-BKUP-0040", "on a VPS nothing runs and the page gets nothing to show (a VPS makes its own backups)",
      vps == ("vps", {"supported": False}) and code == 404, (vps, code))

# ── 0041…0043 restore ────────────────────────────────────────────────
s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]   # bound, not listening: "the app is closed"
newest = B.archives()[0]
rows_now = B.row_counts(HOME / "data" / "app.db")
new = ROOT / "new computer" / ".scalp-app"                     # an empty home
out = B.restore(newest, home=new, port=PORT)
same = {k: (new / k).read_text() == FILES[k] for k in KEPT}
rows = B.row_counts(new / "data" / "app.db")
check("TC-BKUP-0041", "restored into an empty home: every trade table has the same number of rows as the running app had, "
      "the settings are the same, and nothing secret arrived", rows["trades"] == rows_now["trades"] == 700
      and rows["scalp_v3_trades"] == 90 and B.row_counts(new / "slippage" / "slippage.db") == {"orders": 55}
      and all(same.values()) and not (new / "zerodha").exists() and not (new / "license").exists() and out["moved_to"] == "",
      (rows, rows_now, [k for k, v in same.items() if not v]))

old = ROOT / "old" / ".scalp-app"                              # a computer that is in use
shutil.copytree(new, old)
c = db(old / "data" / "app.db", {"trades": 5})                 # newer trades, still in the -wal
(old / "zerodha").mkdir(); (old / "zerodha" / "credentials.json").write_text("MINE")
(old / "state" / "instance_id").write_text("me")
(old / "state" / "IC_V4.json").write_text("newer state")
saved = {p.relative_to(old).as_posix(): p.read_bytes() for p in old.rglob("*") if p.is_file()}
s.listen(1)
try:
    B.restore(newest, home=old, port=PORT); busy_ = ""
except B.BackupError as ex:
    busy_ = str(ex)
s.close()
cut = ROOT / "cut.tar.gz"; cut.write_bytes(newest.read_bytes()[:-4000])
evil = ROOT / "evil.tar.gz"
with tarfile.open(evil, "w:gz") as t:
    ti = tarfile.TarInfo(".scalp-app/../../outside.txt"); ti.size = 1
    t.addfile(ti, io.BytesIO(b"x"))
errs = []
for f_ in (cut, evil, ROOT / "missing.tar.gz"):
    try:
        B.restore(f_, home=old, port=PORT); errs.append("restored")
    except B.BackupError as ex:
        errs.append(str(ex))
real_rc, k_ = B.row_counts, [0]
B.row_counts = lambda p: {}                                    # the last check fails after the files were moved
try:
    B.restore(newest, home=old, port=PORT); errs.append("restored")
except B.BackupError as ex:
    errs.append(str(ex))
B.row_counts = real_rc
after = {p.relative_to(old).as_posix(): p.read_bytes() for p in old.rglob("*") if p.is_file()}
check("TC-BKUP-0042", "refused while the app is running, for a cut-off file, a file that would write outside the folder, and "
      "when the last check fails; the computer's own files are then exactly as before", "running" in busy_ and "restored" not in errs
      and len(errs) == 4 and after == saved and not (ROOT / "outside.txt").exists()
      and not list(old.glob("before-restore-*")) and not list(old.glob(".restore-*")), (busy_, errs, sorted(set(after) ^ set(saved))))
c.close()

sys.path.insert(0, str(REPO / "scripts"))
import restore_backup as RB  # noqa: E402

B.app_home = lambda: old
buf = io.StringIO()
with redirect_stdout(buf):
    rc = (RB.main([str(newest), "--check"], port=PORT), RB.main([str(cut), "--check"], port=PORT),
          RB.main([str(cut)], port=PORT), RB.main(["--wat"], port=PORT), RB.main([str(newest)], port=PORT))
aside = list(old.glob("before-restore-*"))
check("TC-BKUP-0043", "scripts/restore_backup.py: checks a file without changing anything, refuses a bad one, restores a good "
      "one; what it replaced is kept in before-restore-<time>/, the logins and this machine's own id stay",
      rc == (0, 1, 1, 2, 0) and B.row_counts(old / "data" / "app.db")["trades"] == 700
      and not (old / "data" / "app.db-wal").exists() and len(aside) == 1 and B.row_counts(aside[0] / "data" / "app.db")["trades"] == 705
      and (aside[0] / "state" / "IC_V4.json").read_text() == "newer state" and not (old / "state" / "IC_V4.json").exists()
      and (old / "zerodha" / "credentials.json").read_text() == "MINE" and (old / "state" / "instance_id").read_text() == "me",
      (rc, B.row_counts(old / "data" / "app.db"), os.listdir(old / "data"), [B.row_counts(a_ / "data" / "app.db") for a_ in aside], buf.getvalue()))
live.close()

# ── 0047 the backup of a VPS (its own format: no row counts inside, and logins, logs and the licence in it) ──
vps_arc, moved_in = ROOT / "scalp-data-20261224-163000.tar.gz", ROOT / "moved in" / ".scalp-app"
with tarfile.open(vps_arc, "w:gz") as t:
    t.add(new / "data" / "app.db", arcname=".scalp-app/data/app.db")
    for nm in ("state/TMA_V2.json", "zerodha/credentials.json", "license/token.jwt", "logs/app.log", "telegram_config.json"):
        t.add(new / "VERSION", arcname=f".scalp-app/{nm}")
B.restore(vps_arc, home=moved_in, port=PORT)
check("TC-BKUP-0047", "a VPS's own backup can be restored on a desktop: trades and strategy state come in, its logins, licence and logs do not",
      sorted(p.relative_to(moved_in).as_posix() for p in moved_in.rglob("*") if p.is_file()) == ["data/app.db", "state/TMA_V2.json"]
      and B.row_counts(moved_in / "data" / "app.db")["trades"] == 700, sorted(moved_in.rglob("*")))

# ── 0045 the by-hand steps of docs/BACKUPS.md, run as written ──
if os.name != "nt":
    doc = (REPO / "docs" / "BACKUPS.md").read_text(encoding="utf-8")
    steps = doc.split("```bash by-hand")[1].split("```")[0].replace("YYYY-MM-DD", newest.name[13:23])
    hand = ROOT / "hand"
    shutil.copytree(aside[0], hand / ".scalp-app")             # a computer with newer trades still in the -wal
    (hand / ".scalp-app" / "state" / "instance_id").write_text("me")
    c = db(hand / ".scalp-app" / "data" / "app.db", {"trades": 3})
    (hand / ".scalp-app" / "backups").mkdir(); shutil.copy(newest, hand / ".scalp-app" / "backups")
    p_ = subprocess.run(["bash", "-c", steps], env={"HOME": str(hand), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    h = hand / ".scalp-app"
    check("TC-BKUP-0045", "the by-hand restore steps in docs/BACKUPS.md work as written: same trades as in the backup, no "
          "leftover write-ahead file, this machine's own id kept, the old files put aside",
          p_.returncode == 0 and B.row_counts(h / "data" / "app.db")["trades"] == 700 and (h / "state" / "instance_id").read_text() == "me"
          and not (h / "state" / "IC_V4.json").exists() and len(list(h.glob("before-restore*/data/app.db"))) == 1,
          (p_.returncode, p_.stderr))
    c.close()
    time.sleep(1.1)                                            # the folder put aside is named by the second
    c = db(h / "data" / "app.db", {"trades": 9})               # the app ran again; now the same steps a second time
    p_ = subprocess.run(["bash", "-c", steps], env={"HOME": str(hand), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    left_wal = (h / "data" / "app.db-wal").exists()
    check("TC-BKUP-0077", "the by-hand steps done a second time work too: the newer data folder is put aside again, so the backup is never "
          "unpacked over a database in use", p_.returncode == 0 and not left_wal and B.row_counts(h / "data" / "app.db")["trades"] == 700
          and len(list(h.glob("before-restore*/data/app.db"))) == 2, (p_.returncode, p_.stderr, left_wal, sorted(x_.name for x_ in h.iterdir())))
    c.close()
    time.sleep(1.1)
    STAYS = ("instance_id", "instruments_history/NFO_2026-12-01.csv", "dhan_creds.json", "ai_settings.json", "fleet_view_session.json")
    for nm in STAYS:                                           # step 5 says: delete the folder that was put aside
        (h / "state" / nm).parent.mkdir(parents=True, exist_ok=True); (h / "state" / nm).write_text("mine")
    p_ = subprocess.run(["bash", "-c", steps], env={"HOME": str(hand), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    gone_ = [nm for nm in STAYS if not (h / "state" / nm).exists()]
    pc = ROOT / "new mac"                                      # Scalp Terminal never ran here; folders of the user's own in the home
    for nm in ("data/family.txt", "config/mine.txt", "Downloads/x"):
        (pc / nm).parent.mkdir(parents=True); (pc / nm).write_text("mine")
    shutil.copy(newest, pc / "Downloads")
    q_ = subprocess.run(["bash", "-c", steps.replace("~/.scalp-app/backups/", "~/Downloads/")], env={"HOME": str(pc), "PATH": "/usr/bin:/bin"},
                        cwd=pc, capture_output=True, text=True)
    own_ = [nm for nm in ("data/family.txt", "config/mine.txt") if not (pc / nm).exists()]
    check("TC-BKUP-0082", "the by-hand steps leave in place what no backup holds (the contract lists by day, which cannot be fetched again; the "
          "Dhan, AI and Fleet logins), and on a new computer they touch no folder of the user's own", p_.returncode == 0 and not gone_
          and q_.returncode == 0 and not own_ and B.row_counts(pc / ".scalp-app" / "data" / "app.db")["trades"] == 700, (gone_, own_, q_.returncode, q_.stderr[:200]))

# ── 0071…0074 one odd file never stops the backup of the trades ──────
def odd_home(nm):
    h_ = ROOT / nm
    db(h_ / "data" / "app.db", {"trades": 30}).close()
    B.app_home = lambda: h_
    TOLD.clear()
    return h_


at("2027-02-03", "18:00")
h1 = odd_home("odd1")
shutil.copy(h1 / "data" / "app.db", h1 / "data" / "app.db.old")          # an old copy somebody kept, not named .db
(h1 / "exports").mkdir()
shutil.copy(h1 / "data" / "app.db", h1 / "exports" / "mine.sqlite")
r = B.run()
into = ROOT / "odd1 back"
check("TC-BKUP-0071", "a copy of a database under another name (app.db.old, mine.sqlite) goes along as an ordinary file; the backup is "
      "good, nobody is told that something is damaged, and it can be restored",
      r["ok"] and not TOLD and r["left_out"] == [] and B.restore(B.archives()[0], home=into, port=PORT)["files"] == 3
      and B.row_counts(into / "data" / "app.db") == {"trades": 30}, (r, TOLD))

h2 = odd_home("odd2")
c = db(h2 / "recon" / "recon.db", {})
c.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY, v TEXT)"); c.execute("CREATE INDEX ix ON runs (v)")
c.executemany("INSERT INTO runs (v) VALUES (?)", [(str(i) * 20,) for i in range(2000)])
c.execute("PRAGMA wal_checkpoint(TRUNCATE)"); c.close()
rec = h2 / "recon" / "recon.db"
whole, page_, hurt = rec.read_bytes(), 4096, ""
for pg_ in range(3, len(whole) // page_):                      # spoil one index entry: it opens and counts, but fails the check
    raw = bytearray(whole); raw[pg_ * page_ + page_ - 60:pg_ * page_ + page_ - 40] = b"9" * 20
    rec.write_bytes(raw)
    try:
        c = sqlite3.connect(rec); hurt = c.execute("PRAGMA integrity_check").fetchone()[0]
        opens = c.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 2000
    except sqlite3.DatabaseError:
        opens = False
    finally:
        c.close()
    if opens and hurt != "ok":
        break
r = B.run()
check("TC-BKUP-0072", "a damaged side database (reconciliation) is left out and named on the page; the trades are backed up all the same",
      opens and hurt != "ok" and r["ok"] and r["left_out"] == ["recon/recon.db"] and not TOLD
      and B.snapshot()["last"]["left_out"] == ["recon/recon.db"] and "recon/recon.db" not in names(B.archives()[0]), (hurt, r, TOLD))

if os.name != "nt" and os.geteuid() != 0:
    h3 = odd_home("odd3")
    (h3 / "state").mkdir()
    for nm in ("no_access.json", "fine.json"):
        (h3 / "state" / nm).write_text("{}")
    (h3 / "state" / "no_access.json").chmod(0)
    r = B.run()
    check("TC-BKUP-0073", "a file the app may not read is left out and named; the trades and the other files are backed up all the same",
          r["ok"] and r["left_out"] == ["state/no_access.json"] and {"data/app.db", "state/fine.json"} <= set(names(B.archives()[0])), (r, TOLD))

odd_home("odd4")
at("2027-08-01", "18:00"); B.run()                             # the computer's clock was months ahead once
B.start = lambda: STARTED.append("after a wrong clock")
at("2027-02-04", "18:00")
n0, look = len(STARTED), B.backup_job()
s5 = B.snapshot()
B.start = real_start
check("TC-BKUP-0074", "a backup made while the computer's clock was months ahead does not stop the daily ones, and is not shown as the last good one",
      look == "started" and len(STARTED) == n0 + 1 and s5["last"] is None, (look, s5))
B.app_home = lambda: HOME

# ── 0075 what comes back LIVE ──
check("TC-BKUP-0075", "the restore script and the guide say that a strategy that was LIVE is LIVE again after a restore, and to compare the "
      "open positions with Kite before the market opens",
      all("LIVE again" in t_ and "before the market opens" in t_ for t_ in (" ".join(buf.getvalue().split()), " ".join((REPO / "docs" / "BACKUPS.md").read_text(encoding="utf-8").split()))),
      buf.getvalue())

# ── 0078 a second folder that never answers (a network disk that went away, a cloud app that hangs) ──
def settle():                                                  # until the backup that a look started is through
    for t_ in threading.enumerate():
        if t_.name == "data-backup":
            t_.join(10)


odd_home("odd5")
share, other = ROOT / "share", ROOT / "other disk"
share.mkdir(); other.mkdir()
at("2027-02-08", "17:00")                                      # a Monday
RT.settings({"second_dir": str(share)})
real_sha, answer, held_ = B._sha, threading.Event(), [0]


def no_answer(p):
    if share in p.parents:
        held_[0] += 1; answer.wait(60)
    return real_sha(p)


B._sha, B.SECOND_WAIT_S = no_answer, 0.2
looked = []
for day in ("2027-02-08", "2027-02-09", "2027-02-10", "2027-02-11", "2027-02-12"):
    at(day, "18:00"); looked.append(B.backup_job()); settle()
s6, told_ = B.snapshot(), list(TOLD)
RT.settings({"second_dir": str(other)})                        # the user picks another folder while the first copy still hangs
B.SECOND_WAIT_S = 60
at("2027-02-12", "18:30"); start_ok = not B.busy() and B.run()["ok"]
s7 = B.snapshot()["second"]
at("2027-02-12", "20:00"); answer.set()                        # an hour later the first folder answers after all
for t_ in threading.enumerate():
    if t_.name.startswith("data-backup"):
        t_.join(10)
B._sha = real_sha
check("TC-BKUP-0078", "a second folder that never answers does not hold up the daily backups: one a day is made, the page says that the copy did "
      "not finish, one alert follows after 3 days, no more than one copy waits; another folder can be chosen and is used at once",
      looked == ["started"] * 5 and len(B.archives()) == 5 and held_[0] == 1 and not s6["running"] and "did not finish" in s6["second"]["message"]
      and len(told_) == 1 and "second copy" in told_[0] and start_ok and s7["ok_at"] and not s7["message"]
      and len(list(other.rglob("*.tar.gz"))) == 1 and B.snapshot()["second"] == s7, (looked, len(B.archives()), held_, s6, told_, s7))
RT.settings({"second_dir": ""})

# ── 0079 the alerts do not depend on a file that cannot be written ───
odd_home("odd6")
at("2027-02-15", "10:00"); B.backup_job()                      # a Monday; a normal look while there was room
real_write, FREE[0] = B._write, 0


def no_room(name, data):
    raise OSError(errno.ENOSPC, "No space left on device")


B._write, looked = no_room, []
for day, hm in (("2027-02-15", "16:05"), ("2027-02-15", "16:15"), ("2027-02-15", "17:10"), ("2027-02-16", "16:05")):
    at(day, hm); looked.append(B.backup_job()); settle()
full, s8 = [t_ for t_ in TOLD if "must leave at least 3 GB" in t_], B.snapshot()
B._write, FREE[0] = real_write, 500 * 1024 ** 3
at("2027-02-16", "17:10"); looked.append(B.backup_job()); settle()
s9, saved_ = B.snapshot(), B._read("state.json")
h7 = odd_home("odd7")
(h7 / "backups").write_text("a file is in the way")
n_told = []
for hm in ("09:20", "09:30", "09:40", "12:00", "15:40"):        # opened in market hours only: no backup is even tried
    at("2027-02-17", hm); looked.append(B.backup_job()); n_told.append(len(TOLD))
blocked = list(TOLD)
(h7 / "backups").unlink()
at("2027-02-17", "18:00"); looked.append(B.backup_job()); settle()
check("TC-BKUP-0079", "with a completely full disk, or a backups folder that cannot be written, the user is told although nothing can be saved "
      "there: once, not at every look; when it works again the daily backup goes on by itself",
      "error" not in looked and len(full) == 1 and s8["error"] and s9["error"] is None and s9["last"] and saved_["alerted"] == {}
      and n_told[0] == 0 and n_told[-1] == 1 and "cannot write" in blocked[0] and len(B.archives()) == 1, (looked, full, s8, s9, saved_, n_told, blocked))

# ── 0080 a state file with values of the wrong kind (another version wrote it, somebody edited it) ──
bad_ = {}
FUT = at("2030-01-01", "10:00").timestamp()
for i, st_ in enumerate(({"first_seen": "abc"}, {"try": {"ok": False, "at": "x", "message": "m"}}, {"days": 5}, {"first_seen": FUT, "alerted": {"disk": FUT}},
                         {"alerted": {"disk": "x"}}, {"second": {"ok_at": "x", "since": [], "message": 7}})):
    odd_home(f"kind{i}")
    at("2027-02-18", "17:59")
    B._write("settings.json", {"second_dir": str(other)}); B._write("state.json", dict({"first_seen": 1e9}, **st_))
    told_ = 0
    try:
        FREE[0] = 0; B.run(); told_ = sum("tried again every hour" in t_ for t_ in TOLD); FREE[0] = 500 * 1024 ** 3
        B._write("state.json", dict({"first_seen": 1e9}, **st_))
        at("2027-02-18", "18:00")
        j_ = B.backup_job(); settle(); s_ = B.snapshot()
        B._write("state.json", {"last": {"file": s_["last"]["file"], "left_out": "x"}})
        ok_ = (j_ == "started" and len(B.archives()) == 1 and told_ == 1 and not s_["overdue"]
               and B.snapshot()["last"]["left_out"] == [])          # the page joins this list
    except Exception as ex:
        ok_, j_ = False, repr(ex)
    if not ok_:
        bad_[json.dumps(st_)[:60]] = (j_, len(B.archives()), told_)
check("TC-BKUP-0080", "values of the wrong kind in the state file, or times left by a clock that was years ahead, count as missing: the backup is "
      "made, the page works and a full disk is still reported", not bad_, bad_)
B.app_home = lambda: HOME
TOLD.clear()

# ── 0081 restore: a data folder that is a link ───────────────────────
if os.name != "nt":
    lk, real_ = ROOT / "linked" / ".scalp-app", ROOT / "moved elsewhere"
    lk.mkdir(parents=True)
    db(real_ / "app.db", {"trades": 777}).close()
    os.symlink(real_, lk / "data")
    try:
        said = f"restored: {B.restore(newest, home=lk, port=PORT)}"
    except B.BackupError as ex:
        said = str(ex)
    B.app_home = lambda: lk
    why_ = B.run()["message"]
    B.app_home = lambda: HOME
    check("TC-BKUP-0081", "when the data folder is a link to a folder elsewhere, a restore is refused and says why, and the trades there are untouched "
          "(it used to overwrite them without keeping a copy); a backup says the same reason",
          "link" in said and (real_ / "app.db").exists() and B.row_counts(real_ / "app.db") == {"trades": 777}
          and sorted(x_.name for x_ in lk.iterdir() if x_.name != "backups") == ["data"] and "link" in why_, (said, why_, os.listdir(real_), os.listdir(lk)))
TOLD.clear()

# ── 0083 a new Mac: its own Python has none of the app's packages ──
p_ = subprocess.run([sys.executable, "-E", "-S", str(REPO / "scripts" / "restore_backup.py")], capture_output=True, text=True)
out_ = p_.stdout + p_.stderr
check("TC-BKUP-0083", "the restore script, run by a Python without the app's packages, says what is missing and points to the by-hand steps",
      p_.returncode == 1 and "Traceback" not in out_ and "pytz" in out_ and "docs/BACKUPS.md" in out_, (p_.returncode, out_[-300:]))

# ── 0084 the Telegram text, 0085 a USB disk on Windows ───────────────
sent, was_ = [], {k_: sys.modules.get(k_) for k_ in ("app.api.telegram_api", "app.event_bus.inapp_events")}
sys.modules["app.api.telegram_api"] = types.SimpleNamespace(notify_system_alert=sent.append)
sys.modules["app.event_bus.inapp_events"] = types.SimpleNamespace(record_alert=lambda code, m, severity: sent.append(m))
real_tell('schema: near "<": error & more')
for k_, v_ in was_.items():
    sys.modules.pop(k_) if v_ is None else sys.modules.__setitem__(k_, v_)
check("TC-BKUP-0084", "an error text with < or & in it still arrives on Telegram (sent as HTML, which refuses a bare <); the bell shows it as it is",
      len(sent) == 2 and sent[0] == 'schema: near "<": error & more' and sent[1]["message"] == 'schema: near "&lt;": error &amp; more', sent)
W, X = PureWindowsPath, PurePosixPath
check("TC-BKUP-0085", "on Windows the root of a disk can be the second folder (a USB disk is E:\\); a bare drive letter and the root of a Mac cannot",
      [B._whole(q) for q in (W("E:\\"), W("D:\\Backups"), W("E:"), W("\\Backups"), X("/"), X("//"), X("/Volumes/USB"), X("Documents"))]
      == [True, True, False, False, False, False, True, False])

# ── 0086 which account a strategy trades on ──
check("TC-BKUP-0086", "the restore script and the guide say that the choice of the second account (Angel One) is not in a backup, and that without it "
      "the strategy trades on Zerodha", all("Angel One" in t_ and "trades on Zerodha" in t_ for t_ in
      (" ".join(buf.getvalue().split()), " ".join((REPO / "docs" / "BACKUPS.md").read_text(encoding="utf-8").split()))), buf.getvalue()[-400:])

# ── 0044 wired into the app ──
api = (REPO / "backend" / "app" / "api_server.py").read_text(encoding="utf-8")
check("TC-BKUP-0044", "the app mounts /api/backup before the page files and has the scheduler look every 10 minutes",
      "app.include_router(backup_router)" in api and api.index("app.include_router(backup_router)") < api.index("def boot_status")
      and 'id="data_backup"' in api and "backup_job" in api)

os.chdir(REPO)
shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed" + (f": {FAILS}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
