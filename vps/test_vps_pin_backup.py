# vps/test_vps_pin_backup.py
# ── VPS_PIN_BACKUP_20261208 ── (TD-174) TC-VPS-0020…0031
# (1) On a VPS, `scalp-update install` without --version and the installer without
#     --version install the Min App Ver release (licence server), never simply the
#     newest published one, and never go backwards.
# (2) Nightly data backup (vps/scalp_vps_backup.py + scalp-backup.timer).
# Hermetic: temp ROOT and HOME, the licence server and GitHub are stubs, releases
# signed with a throw-away key, restart and health replaced by shell hooks.
#   python3 vps/test_vps_pin_backup.py      (from the repo root)
import base64
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(tempfile.mkdtemp(prefix="vpspin_root_"))
os.environ.update(HOME=str(ROOT), SCALP_VPS_ROOT=str(ROOT), SCALP_VPS_PYTHON=sys.executable,
                  SCALP_VPS_SMOKE_IMPORTS="", SCALP_VPS_HEALTH_TIMEOUT="2",
                  SCALP_VPS_RESTART_CMD=f"echo restart >> {ROOT}/restarts.log", SCALP_VPS_HEALTH_CMD="true",
                  SCALP_LICENSE_SERVER="https://lic-a.invalid http://lic-b.invalid")
sys.path.insert(0, str(HERE))
import scalp_vps_update as U   # noqa: E402
import scalp_vps_backup as B   # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey   # noqa: E402

OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


# ── signed test releases ─────────────────────────────────────────────
SK = Ed25519PrivateKey.generate()
KID = os.urandom(8)
from cryptography.hazmat.primitives import serialization as ser   # noqa: E402
_pk = SK.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
PUB = base64.b64encode(("untrusted comment: test key\n" + base64.b64encode(b"Ed" + KID + _pk).decode()
                        + "\n").encode()).decode()
U.PUBKEY_B64 = PUB
OUT = Path(tempfile.mkdtemp(prefix="vpspin_out_"))


def sign(data: bytes) -> str:
    sig = SK.sign(hashlib.blake2b(data, digest_size=64).digest())
    trusted = "timestamp:1\tfile:x"
    text = ("untrusted comment: sig\n" + base64.b64encode(b"ED" + KID + sig).decode() + "\n"
            + "trusted comment: " + trusted + "\n" + base64.b64encode(SK.sign(sig + trusted.encode())).decode() + "\n")
    return base64.b64encode(text.encode()).decode()


TARS = {}


def make_release(version):
    files = {"backend/main.py": "print('hi')\n", "backend/requirements.txt": "# none\n",
             "backend/app/version_stamp.txt": version + "\n", "frontend/build/index.html": "<html></html>\n",
             "vps/scalp_vps_update.py": "# updater\n", "RELEASE.json": json.dumps({"version": version})}
    tar = OUT / f"Scalp-v{version}-linux-x86_64.tar.gz"
    with tarfile.open(tar, "w:gz") as t:
        for name, body in files.items():
            b = body.encode()
            ti = tarfile.TarInfo(f"scalp-{version}/{name}")
            ti.size, ti.mode = len(b), 0o644
            t.addfile(ti, io.BytesIO(b))
    TARS[version] = tar
    return tar


for v in ("12.0.53", "12.0.54", "12.0.55"):
    make_release(v)

# ── stub network: licence server + GitHub manifests ──────────────────
NET = {"min": "12.0.54", "lic_down": set(), "built": {}}      # built: release -> version it carries
ASKED = []


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_urlopen(url, timeout=60):
    ASKED.append(url)
    if url.endswith("/min_version"):
        base = url[: -len("/min_version")]
        if base in NET["lic_down"]:
            raise OSError("connection refused")
        return Resp(json.dumps({"min_version": NET["min"]}).encode())
    if "/latest/download/" in url:
        v = "12.0.55"                                   # the newest published
    else:
        v = url.split("/download/v")[1].split("/")[0]
    built = NET["built"].get(v, v)
    return Resp(json.dumps({"version": built, "platforms": {"linux-x86_64": {
        "url": f"{U.RELEASES_REPO}/download/v{v}/Scalp-v{built}-linux-x86_64.tar.gz",
        "signature": sign(TARS[built].read_bytes())}}}).encode())


U._urlopen = fake_urlopen
U.download = lambda url, dest: Path(dest).write_bytes(TARS[url.rsplit("/Scalp-v", 1)[1].split("-linux")[0]].read_bytes())


def restarts():
    p = ROOT / "restarts.log"
    return len(p.read_text().splitlines()) if p.exists() else 0


def run_install(**kw):
    ASKED.clear()
    try:
        with U.Lock():
            return U.install(**kw), None
    except U.UpdateError as e:
        return None, str(e)


# first install: 12.0.53 by version (the starting point)
run_install(version="12.0.53", restart=False)
base_restarts = restarts()

# ── 0020: no --version = the Min App Ver release, not the newest ────
v, err = run_install()
check("TC-VPS-0020 `scalp-update install` without --version installs the Min App Ver release (12.0.54), not "
      "the newest published one (12.0.55); GitHub's 'latest' is never asked",
      v == "12.0.54" and U.current_version() == "12.0.54" and restarts() == base_restarts + 1
      and not any("/latest/" in u for u in ASKED)
      and any(u.endswith("/download/v12.0.54/latest-linux-x86_64.json") for u in ASKED), (v, err, ASKED))

# ── 0021: at or above Min App Ver = nothing ──────────────────────────
r0 = restarts()
v_same, _ = run_install()
run_install(version="12.0.55")                         # Anbu tests 12.0.55 by hand
r1 = restarts()
v_above, _ = run_install()
st = U.read_json(U.data_dir() / "update-status.json", {})
check("TC-VPS-0021 at or above Min App Ver an install without --version changes nothing (no download, no "
      "restart, never back down from a newer hand-installed version)",
      v_same == "12.0.54" and v_above == "12.0.55" and U.current_version() == "12.0.55" and restarts() == r1
      and r1 == r0 + 1 and st.get("state") == "done" and "at or above Min App Ver" in st.get("message", ""),
      (v_same, v_above, U.current_version(), st))

# ── 0022: licence server unreachable / Min App Ver unset → refuse ────
NET["min"] = "12.0.60"
NET["lic_down"] = {"https://lic-a.invalid", "http://lic-b.invalid"}
v_down, e_down = run_install()
asked_down = list(ASKED)
NET["lic_down"] = set()
NET["min"] = ""
v_unset, e_unset = run_install()
check("TC-VPS-0022 licence server unreachable, or Min App Ver not set: the install is refused with a clear "
      "message and never falls back to the newest published release",
      v_down is None and "cannot read Min App Ver" in (e_down or "") and v_unset is None
      and "not set" in (e_unset or "") and U.current_version() == "12.0.55"
      and not any("scalp-releases" in u for u in asked_down), (e_down, e_unset, asked_down))

# ── 0023: HTTPS down → the plain port answers ───────────────────────
NET["min"] = "12.0.54"
NET["lic_down"] = {"https://lic-a.invalid"}
ASKED.clear()
mv = U.fetch_min_version()
NET["lic_down"] = set()
default_urls = subprocess.run([sys.executable, "-c", "import scalp_vps_update as U; print(U.LICENSE_URLS)"],
                              cwd=str(HERE), capture_output=True, text=True,
                              env={k: v for k, v in os.environ.items() if k != "SCALP_LICENSE_SERVER"}).stdout
check("TC-VPS-0023 Min App Ver is read over HTTPS first and from the plain port when HTTPS fails (as the app "
      "does); the default addresses are the licence server's",
      mv == "12.0.54" and ASKED == ["https://lic-a.invalid/min_version", "http://lic-b.invalid/min_version"]
      and "https://139-59-8-202.sslip.io:8443" in default_urls and "http://139.59.8.202:9100" in default_urls,
      (mv, ASKED, default_urls))

# ── 0024: the Min App Ver release carries an older Linux build ──────
run_install(version="12.0.54")
NET["min"], NET["built"] = "12.0.55", {"12.0.55": "12.0.53"}   # 12.0.55 copied 12.0.53's Linux manifest forward
r2 = restarts()
v_cf, _ = run_install()
NET["built"] = {}
check("TC-VPS-0024 a Min App Ver release whose Linux build is older than the running one (copied-forward "
      "manifest) installs nothing: never a downgrade",
      v_cf == "12.0.54" and U.current_version() == "12.0.54" and restarts() == r2, (v_cf, U.current_version()))

# ── 0025: check ──────────────────────────────────────────────────────
NET["min"] = "12.0.55"
buf = io.StringIO()
_so, sys.stdout = sys.stdout, buf
rc = U.main(["check"])
sys.stdout = _so
out = json.loads(buf.getvalue())
check("TC-VPS-0025 `scalp-update check` shows the running version, Min App Ver and the newest published one; "
      "update_available follows Min App Ver",
      rc == 0 and out == {"current": "12.0.54", "min_app_ver": "12.0.55", "newest_published": "12.0.55",
                          "update_available": True}, out)

# ── 0026: the installer's Min App Ver block ──────────────────────────
SRC = (HERE / "install-scalp-vps.sh").read_text()
BLOCK = SRC[SRC.index("# >>> min-app-ver"):SRC.index("# <<< min-app-ver")]


def run_block(version="", answers=None, current=None, tarball=""):
    """answers: url -> JSON body (missing = curl fails). Returns (rc, VERSION, stdout)."""
    t = Path(tempfile.mkdtemp(prefix="vps_inst_"))
    (t / "bin").mkdir()
    (t / "answers.json").write_text(json.dumps(answers or {}))
    (t / "bin" / "curl").write_text(
        "#!/bin/sh\nfor a; do u=\"$a\"; done\n"
        f"exec {sys.executable} -c 'import json,sys; a=json.load(open(\"{t}/answers.json\")); "
        "u=sys.argv[1]; sys.stdout.write(a[u]) if u in a else sys.exit(22)' \"$u\"\n")
    (t / "bin" / "curl").chmod(0o755)
    home = t / "home"
    (home / "releases").mkdir(parents=True)
    if current:
        (home / "releases" / current).mkdir()
        os.symlink(f"releases/{current}", home / "current")
    script = ("set -euo pipefail\nok() { echo \"OK $*\"; }\ndie() { echo \"DIE $*\"; exit 1; }\n"
              f'HOME_DIR="{home}"; VERSION="{version}"; TARBALL="{tarball}"\n' + BLOCK + '\necho "VERSION=$VERSION"\n')
    env = dict(os.environ, PATH=f"{t}/bin:" + os.environ["PATH"])
    r = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
    got = [ln.split("=", 1)[1] for ln in r.stdout.splitlines() if ln.startswith("VERSION=")]
    return r.returncode, (got[0] if got else None), r.stdout + r.stderr


A = "https://lic-a.invalid/min_version"
Bu = "http://lic-b.invalid/min_version"
fresh = run_block(answers={A: '{"min_version":"12.0.54"}'})
fallback = run_block(answers={Bu: '{"min_version":"v12.0.54"}'})
keep_newer = run_block(answers={A: '{"min_version":"12.0.54"}'}, current="12.0.56")
older = run_block(answers={A: '{"min_version":"12.0.54"}'}, current="12.0.9")
given = run_block(version="12.0.50", answers={})
down = run_block(answers={})
unset = run_block(answers={A: '{"min_version":null}'})
check("TC-VPS-0026 installer without --version: installs Min App Ver (HTTPS, else the plain port); a re-run "
      "keeps an install already above it (version order, 12.0.56 > 12.0.54 > 12.0.9 → upgrades 12.0.9); "
      "--version is used as given; unreachable or unset → stops with a message",
      fresh[:2] == (0, "12.0.54") and fallback[:2] == (0, "12.0.54") and keep_newer[:2] == (0, "12.0.56")
      and older[:2] == (0, "12.0.54") and given[:2] == (0, "12.0.50")
      and down[0] == 1 and "DIE could not read Min App Ver" in down[2] and unset[0] == 1,
      [fresh, fallback, keep_newer, older, given, down[:2], unset[:2]])

# ── backups ──────────────────────────────────────────────────────────
APP = ROOT / ".scalp-app"
(APP / "data").mkdir(parents=True, exist_ok=True)
(APP / "state").mkdir(exist_ok=True)
(APP / "backtest" / "recorder").mkdir(parents=True, exist_ok=True)
(APP / "strategies").mkdir(exist_ok=True)
(APP / "strategies" / "VET_V1.json").write_text('{"trade_execution_mode": "PAPER"}')
(APP / "backtest" / "recorder" / "NIFTY.db").write_bytes(os.urandom(4096))
db = APP / "data" / "app.db"
w = sqlite3.connect(str(db))
w.execute("PRAGMA journal_mode=WAL")
w.execute("PRAGMA wal_autocheckpoint=0")
w.execute("CREATE TABLE trades (id INTEGER PRIMARY KEY, sym TEXT)")
w.executemany("INSERT INTO trades (sym) VALUES (?)", [(f"NIFTY{i}",) for i in range(500)])
w.commit()                                    # rows live in app.db-wal, not yet in app.db
w.execute("INSERT INTO trades (sym) VALUES ('UNCOMMITTED')")   # an open write transaction (app mid-trade)
wal_size = (APP / "data" / "app.db-wal").stat().st_size

rc = B.main(["run"])
w.rollback()
arcs = B.archives()
names = []
restored = Path(tempfile.mkdtemp(prefix="vps_restore_"))
if arcs:
    with tarfile.open(arcs[0]) as t:
        names = t.getnames()
        t.extractall(restored, filter="data") if hasattr(tarfile, "data_filter") else t.extractall(restored)
rdb = restored / ".scalp-app" / "data" / "app.db"
try:
    rows = sqlite3.connect(str(rdb)).execute("SELECT count(*), sum(sym='UNCOMMITTED') FROM trades").fetchone()
except Exception as e:                       # e.g. a plain file copy without the WAL: no table at all
    rows = repr(e)
check("TC-VPS-0027 a backup taken while the app is writing holds every committed trade (even ones still only in "
      "the WAL), none of the half-written one, and passes SQLite's check",
      rc == 0 and wal_size > 0 and rows == (500, 0), (rc, wal_size, rows))
check("TC-VPS-0028 the archive restores with one `tar -xzf … -C /home/scalp` to .scalp-app/ (settings, "
      "database), without backtest/ and without -wal/-shm files; only the owner can read it",
      ".scalp-app/strategies/VET_V1.json" in names and ".scalp-app/data/app.db" in names
      and not any("backtest" in n or n.endswith(("-wal", "-shm")) for n in names)
      and (restored / ".scalp-app" / "strategies" / "VET_V1.json").read_text() == '{"trade_execution_mode": "PAPER"}'
      and oct(arcs[0].stat().st_mode & 0o777) == "0o600" and oct(B.backups_dir().stat().st_mode & 0o777) == "0o700",
      names[:20])

# ── 0029: keep the newest 14 ─────────────────────────────────────────
for i in range(20):
    (B.backups_dir() / f"{B.PREFIX}20261101-1630{i:02d}.tar.gz").write_bytes(b"x")
(B.backups_dir() / ".tmp-scalp-data-leftover.tar.gz").write_bytes(b"x")
first = arcs[0].name
rc2 = B.main(["run"])
left = [p.name for p in B.archives()]
check("TC-VPS-0029 after each run only the newest 14 archives are kept (the oldest go first) and half-written "
      "leftovers are removed",
      rc2 == 0 and len(left) == 14 and first in left and "scalp-data-20261101-163000.tar.gz" not in left
      and not list(B.backups_dir().glob(".tmp-*")) and not list(B.backups_dir().glob(".stage-*")), left)

# ── 0030: failures are reported ──────────────────────────────────────
real_min = B.MIN_FREE
B.MIN_FREE = 1 << 60
rc_disk = B.main(["run"])
s_disk = json.loads((B.vps_dir() / "backup-status.json").read_text())
B.MIN_FREE = real_min
os.environ["SCALP_VPS_ROOT"] = str(ROOT / "nowhere")
rc_none = B.main(["run"])
os.environ["SCALP_VPS_ROOT"] = str(ROOT)
logtxt = (B.vps_dir() / "backup.log").read_text()
check("TC-VPS-0030 a backup that cannot run (not enough free disk, no app data) exits 1, writes nothing, and "
      "says so in backup-status.json and backup.log",
      rc_disk == 1 and s_disk.get("state") == "failed" and "free disk" in s_disk.get("message", "")
      and rc_none == 1 and "backup FAILED" in logtxt and len(B.archives()) == 14, (rc_disk, s_disk, rc_none))

# ── 0031: the installer wires the nightly timer ──────────────────────
uninstall = SRC[SRC.index("if [ \"$UNINSTALL\" = 1 ]"):SRC.index("# ── packages")]
check("TC-VPS-0031 installer: scalp-backup.timer runs daily at 16:30 IST (after the close), catches up a missed "
      "run, runs as scalp at low priority and is enabled; `scalp-backup` command; uninstall removes them and "
      "keeps the backups; the release package carries vps/",
      "OnCalendar=*-*-* 16:30:00 Asia/Kolkata" in SRC and "Persistent=true" in SRC
      and "vps/scalp_vps_backup.py run" in SRC and "systemctl enable --now scalp-backup.timer" in SRC
      and "IOSchedulingClass=idle" in SRC and "/usr/local/bin/scalp-backup" in SRC
      and "scalp-backup.timer" in uninstall and "/etc/systemd/system/scalp-backup.timer" in uninstall
      and all("backups" not in ln for ln in uninstall.splitlines() if "rm -" in ln)
      and "git archive --format=tar HEAD backend vps" in (HERE / "build_linux_release.sh").read_text())

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
