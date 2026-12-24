#!/usr/bin/env python3
# license_server/test_pull_backup.py — ── BACKUPS_20261224 ── (TD-344) TC-BKUP-0060…0070, 0076
#
# pull-backup.command with a made-up server: `ssh` on the PATH is a stand-in that runs the remote commands on two temp
# folders, so nothing outside this folder is reached. The passphrase is typed through a pseudo-terminal.
#
#   python3 scripts/run_suites.py license_server/test_pull_backup.py
import json
import os
import plistlib
import pty
import re
import secrets
import select
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if sys.platform != "darwin":
    print("skipped: a Mac script (launchd, /dev/tty as on a Mac)")
    sys.exit(0)

ROOT = Path(tempfile.mkdtemp(prefix="pull_backup_test_"))
HOME, BIN, LOG = ROOT / "home", ROOT / "bin", ROOT / "calls.log"
LIC, MON = ROOT / "srv" / "lic", ROOT / "srv" / "mon"
DEST = HOME / ".scalp-app" / "server_backups"
for d in (HOME, BIN, LIC / "secrets", LIC / "data" / "vps_backups", MON / "secrets", ROOT / "repo" / "license_server", ROOT / "repo" / "monitor_server"):
    d.mkdir(parents=True)
fails, n = [], 0
ADDR = "192.0.2.10"                                    # an address reserved for examples


def check(tc, name, ok, d=""):
    global n
    n += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + ("" if ok else f"  [{str(d)[:700]}]"))
    if not ok:
        fails.append(tc)


def tool(name, body):
    p = BIN / name
    p.write_text(f'#!/bin/bash\nprintf "%s\\n" "{name} $*" >> "{LOG}"\n{body}\n')
    p.chmod(0o755)


REAL_OPENSSL, REAL_DF = shutil.which("openssl"), shutil.which("df")
tool("ssh", '''while [[ "${1:-}" == -* ]]; do case "$1" in -o|-i) shift 2 ;; *) shift ;; esac; done
shift
[ -z "${FAKE_DOWN:-}" ] || { echo "ssh: connect to host example port 22: Operation timed out" >&2; exit 255; }
export COPYFILE_DISABLE=1
if [ -n "${FAKE_CUT:-}" ]; then bash -c "$*" | head -c 400; exit 0; fi
exec bash -c "$*"''')
tool("crontab", 'echo "17 1 * * * nightly # scalp-license-backup"')
tool("launchctl", "exit 0")
tool("osascript", "exit 0")
tool("openssl", f'exec {REAL_OPENSSL} "$@"')
tool("df", f'if [ -n "${{FAKE_FULL:-}}" ]; then echo H; echo "x 100 90 1000 99% /"; else exec {REAL_DF} "$@"; fi')

# the real deploy scripts, with this test's server in the lines that name it
for name, folder, where in (("deploy-license-server.command", "license_server", LIC), ("deploy-monitor.command", "monitor_server", MON)):
    s = (HERE.parent / folder / name).read_text(encoding="utf-8")
    s = re.sub(r'(?m)^REMOTE_DIR="[^"]*"', f'REMOTE_DIR="{where}"', s)
    s = re.sub(r'(?m)^DROPLET_IP="[^"]+"', f'DROPLET_IP="{ADDR}"', s)
    (ROOT / "repo" / folder / name).write_text(s, encoding="utf-8")
SCRIPT = ROOT / "repo" / "license_server" / "pull-backup.command"
shutil.copy(HERE / "pull-backup.command", SCRIPT)
SCRIPT.chmod(0o755)


def db(path, tables):
    c = sqlite3.connect(path, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA wal_autocheckpoint=0")
    for t, k in tables.items():
        c.execute(f"CREATE TABLE IF NOT EXISTS {t} (id INTEGER PRIMARY KEY, v TEXT)")
        c.executemany(f"INSERT INTO {t} (v) VALUES (?)", [("x" * 50,)] * k)
    return c


live = (db(LIC / "licenses.db", {"licenses": 12, "server_meta": 3}), db(MON / "monitor.db", {"users": 2, "events": 500}))
KEYTEXT = secrets.token_hex(24)
for p in (LIC / "secrets" / "private_key.pem", LIC / "secrets" / "admin_secret.txt", MON / "secrets" / "monitor.json"):
    p.write_text(KEYTEXT)
(LIC / "notify_state.json").write_text('{"a": 1}')
(LIC / "data" / "engine_leases.json").write_text("{}")
(LIC / "data" / "vps_backups" / "x.tar.gz").write_text("a VPS backup")
ENV = {"HOME": str(HOME), "PATH": f"{BIN}:/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": os.environ.get("TMPDIR", "/tmp")}
# the stand-in server's sqlite3 and python3 are this Mac's own
for t in ("python3", "sqlite3"):
    if not shutil.which(t, path=ENV["PATH"]):
        (BIN / t).symlink_to(shutil.which(t))


def run(*args, **env):
    """No terminal: like launchd, or a script."""
    p = subprocess.run([str(SCRIPT), *args], env={**ENV, **env}, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       start_new_session=True, timeout=120)
    return p.returncode, (p.stdout + p.stderr).strip()


def tree(p):
    return {f.relative_to(p).as_posix(): f.read_bytes() for f in sorted(p.rglob("*")) if f.is_file()}


def count(path, table):
    c = sqlite3.connect(path)
    try:
        return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        c.close()


def calls(name=""):
    return [x for x in (LOG.read_text().splitlines() if LOG.exists() else []) if x.startswith(name)]


def unpacked():
    """Today's copy, unpacked: {path: bytes} and the folder."""
    d = Path(tempfile.mkdtemp(dir=ROOT))
    if one.exists():
        with tarfile.open(one) as t:
            for m in t:
                if m.isfile():
                    q = d / m.name[len("server/"):]
                    q.parent.mkdir(parents=True, exist_ok=True)
                    q.write_bytes(t.extractfile(m).read())
    return tree(d), d


def copies():
    return sorted(p.name for p in DEST.glob("server-*"))


TODAY = time.strftime("%Y-%m-%d")
one = DEST / f"server-{TODAY}.tar.gz"


def server():                                          # databases by content: SQLite may merge its -wal at any time
    return ({k: v for k, v in tree(ROOT / "srv").items() if ".db" not in k},
            count(LIC / "licenses.db", "licenses"), count(MON / "monitor.db", "events"))


before = server()

# ── 0060 / 0061 one copy ─────────────────────────────────────────────
rc, out = run()
got, box = unpacked()
modes = {oct(stat.S_IMODE(p.stat().st_mode)) for p in DEST.iterdir()}
check("TC-BKUP-0060", "one run brings both databases whole (rows still in the write-ahead file included) and the files needed to "
      "set the services up again; one plain line; folder 0700, files 0600; nothing half-made left",
      rc == 0 and len(out.splitlines()) == 1 and "Server backup ok: 12 licences, 2 Fleet Monitor users" in out
      and count(box / "license/licenses.db", "licenses") == 12 and count(box / "monitor/monitor.db", "events") == 500
      and {"license/notify_state.json", "license/data/engine_leases.json", "system/crontab.txt"} <= set(got)
      and modes == {"0o600"} and oct(stat.S_IMODE(DEST.stat().st_mode)) == "0o700" and [p.name for p in DEST.iterdir()] == [one.name],
      (rc, out, sorted(got), modes))
after = server()
check("TC-BKUP-0061", "no key, admin secret or bot token is in it, no VPS backup either; the server's data is unchanged and "
      "its temp folder is gone", got and not [k for k, v in got.items() if KEYTEXT.encode() in v or b"a VPS backup" in v]
      and before == after and not list(Path("/var/tmp").glob("scalp-pull.*")),
      (before[1:], after[1:], list(Path("/var/tmp").glob("scalp-pull.*"))))
c1 = calls("ssh")
check("TC-BKUP-0062", "the address, user and folders come from the deploy scripts; the script itself names no address, and both "
      "real deploy scripts still have the lines it reads", len(c1) == 1 and f"root@{ADDR}" in c1[0] and str(LIC) in c1[0]
      and not re.search(r"\d{1,3}[.-]\d{1,3}[.-]\d{1,3}[.-]\d{1,3}", SCRIPT.read_text())
      and all(re.search(rf'(?m)^{v}="', (HERE.parent / f).read_text(encoding="utf-8")) for v in ("DROPLET_IP", "SSH_USER", "SSH_KEY", "REMOTE_DIR")
              for f in ("license_server/deploy-license-server.command", "monitor_server/deploy-monitor.command")), c1)

# ── 0063 fourteen, one a day ─────────────────────────────────────────
for i in range(1, 17):
    shutil.copy(one, DEST / f"server-2026-01-{i:02d}.tar.gz")
live[0].execute("INSERT INTO licenses (v) VALUES ('new')")
rc, out = run()
have = copies()
check("TC-BKUP-0063", "a second run on the same day replaces that day's copy; the newest 14 days are kept",
      rc == 0 and len(have) == 14 and have[-1] == one.name and have[0] == "server-2026-01-04.tar.gz" and count(unpacked()[1] / "license/licenses.db", "licenses") == 13
      and "14 kept" in out, (rc, out, have))

# ── 0064 nothing good is lost ────────────────────────────────────────
keep = tree(DEST)
res = {"down": run(FAKE_DOWN="1"), "cut": run(FAKE_CUT="1"), "full": run(FAKE_FULL="1")}
raw = (LIC / "licenses.db")
live[0].close()
good = raw.read_bytes()
raw.write_bytes(good[:4096] + b"\x5a" * 4096 + good[8192:])
res["damaged"] = run()
raw.unlink()
res["missing"] = run()
db(raw, {"licenses": 0}).close()
res["empty"] = run()
raw.write_bytes(good)
check("TC-BKUP-0064", "server not reachable, transfer cut off, disk full, database damaged, missing or without licences: exit 1, one "
      "plain line that says why, and every earlier copy stays as it was",
      all(r[0] == 1 and len(r[1].splitlines()) == 1 and "NOT made" in r[1] for r in res.values()) and tree(DEST) == keep
      and "timed out" in res["down"][1] and "did not arrive whole" in res["cut"][1] and "3 GB" in res["full"][1]
      and "no licences" in res["empty"][1] and "not on the server" in res["missing"][1], res)


# ── 0065…0067 the secrets ────────────────────────────────────────────
def typed(answers):
    """Run --with-key on a pseudo-terminal and type the answers at the prompts."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execve(str(SCRIPT), [str(SCRIPT), "--with-key"], ENV)
    out, left, end = b"", list(answers), time.time() + 120
    seen = 0
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                b = os.read(fd, 4096)
            except OSError:
                break
            if not b:
                break
            out += b
        prompts = out.count(b"never be opened): ") + out.count(b"same again: ")
        if left and prompts > seen:
            seen += 1
            time.sleep(0.3)                            # the script turns the echo off before it reads
            os.write(fd, left.pop(0).encode() + b"\n")
    os.close(fd)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), out.decode(errors="replace")


LOG.unlink()
word = secrets.token_hex(10)
rc, out = typed([word, word])
enc = DEST / f"keys-{TODAY}.tar.gz.enc"
blob = enc.read_bytes() if enc.exists() else b""
pt = ROOT / "opened.tar.gz"
doc = (HERE.parent / "docs" / "BACKUPS.md").read_text(encoding="utf-8")
opts = re.search(r"openssl (enc -d [^\n]*?) -in ", doc).group(1).split()          # the command the guide gives
subprocess.run([REAL_OPENSSL, *opts, "-in", str(enc), "-out", str(pt), "-pass", "stdin"], input=word.encode(), capture_output=True)
try:
    with tarfile.open(pt) as t:
        names = {m.name for m in t if m.isfile()}
        key_back = KEYTEXT.encode() in b"".join(t.extractfile(m).read() for m in t.getmembers() if m.isfile())
except Exception as e:
    names, key_back = {repr(e)}, False
check("TC-BKUP-0065", "--with-key asks for a passphrase twice and stores the server's secrets locked with it (readable by this user "
      "only); the command in docs/BACKUPS.md opens it again", rc == 0 and "secrets locked in" in out and len(names) == 3 and key_back
      and blob[:8] == b"Salted__" and oct(stat.S_IMODE(enc.stat().st_mode)) == "0o600", (rc, out, names))
everywhere = b"".join(tree(DEST).values()) + LOG.read_bytes() + out.encode()
check("TC-BKUP-0066", "the passphrase is on no command line, in no file and not on the screen; the secrets are nowhere unlocked",
      word.encode() not in everywhere and KEYTEXT.encode() not in everywhere and calls("openssl"), out)
enc.unlink()
spaced = f"  {word} \\ {word} "                         # spaces at both ends and a backslash: typed the same way it must open the file
rc, out = typed([spaced, spaced])
r_ = subprocess.run([REAL_OPENSSL, *opts, "-in", str(enc), "-pass", "stdin"], input=spaced.encode(), capture_output=True)
check("TC-BKUP-0076", "the passphrase is used exactly as typed, spaces at its ends included, so the same words open the file later",
      rc == 0 and r_.returncode == 0 and r_.stdout[:2] == b"\x1f\x8b", (rc, out, r_.stderr[:200]))
enc.unlink()
(LIC / "secrets" / "private_key.pem").rename(LIC / "secrets" / "gone")
nokey = typed([word, word])
(LIC / "secrets" / "gone").rename(LIC / "secrets" / "private_key.pem")
check("TC-BKUP-0070", "when the signing key does not come through, the run says that the databases were copied but not the secrets, and "
      "leaves no useless locked file", nokey[0] == 1 and "but NOT the secrets" in nokey[1] and not enc.exists() and one.exists(), nokey)
n0 = len(calls("ssh"))
bad = {"different": typed([word, word + "x"]), "short": typed(["abc", "abc"]), "no keyboard": run("--with-key"), "scheduled": run("--with-key", "--scheduled")}
rc_wat = run("--wat")[0]
check("TC-BKUP-0067", "two different passphrases, a short one, no keyboard, or the daily run: refused before the server is contacted",
      all(r[0] == 1 and "NOT made" in r[1] for r in bad.values()) and len(calls("ssh")) == n0 and not enc.exists() and rc_wat == 2, bad)

# ── 0068 / 0069 the daily run ────────────────────────────────────────
rc, out = run("--install-schedule")
pl = HOME / "Library" / "LaunchAgents" / "com.scalp.server-backup.plist"
job = plistlib.loads(pl.read_bytes()) if pl.exists() else {}
on = calls("launchctl")
keep = copies()
rc2, out2 = run("--uninstall")
check("TC-BKUP-0068", "--install-schedule sets up a daily run on this Mac, without the secrets; --uninstall removes it and keeps the copies",
      rc == 0 and job.get("ProgramArguments") == ["/bin/bash", str(SCRIPT), "--scheduled"] and job.get("StartCalendarInterval") == {"Hour": 18, "Minute": 15}
      and any("bootstrap" in x for x in on) and rc2 == 0 and not pl.exists() and copies() == keep, (rc, out, job, on, rc2, out2))
LOG.unlink()
rc, out = run("--scheduled")
asks = "BatchMode=yes" in calls("ssh")[0]
quiet = run("--scheduled", FAKE_DOWN="1")
told0 = len(calls("osascript"))
for p in DEST.glob("server-*"):
    os.utime(p, (time.time() - 4 * 86400,) * 2)
loud = run("--scheduled", FAKE_DOWN="1")
check("TC-BKUP-0069", "the daily run never waits for a question; when it fails, a Mac notification comes only once the newest good "
      "copy is over 3 days old", rc == 0 and asks and quiet[0] == loud[0] == 1 and told0 == 0 and len(calls("osascript")) == 1,
      (rc, out, asks, quiet, told0, loud))

live[1].close()
shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{n - len(fails)} passed, {len(fails)} failed" + (f": {fails}" if fails else ""))
sys.exit(1 if fails else 0)
