#!/bin/bash
# =====================================================================
# pull-backup.command — ── BACKUPS_20261224 ── (TD-344)
#
# Copies the licence server's data to this Mac: the licence database, the Fleet Monitor's database (same server) and
# the small files needed to set both services up again. The nightly copies on the server itself are lost with it.
# Double-click in Finder, or:
#
#   ./license_server/pull-backup.command                     one copy now
#   ./license_server/pull-backup.command --with-key          the same, plus the secrets (the signing key, the admin
#                                                            secret, bot tokens), locked with a passphrase you type
#   ./license_server/pull-backup.command --install-schedule  every day at 18:15 (without the secrets)
#   ./license_server/pull-backup.command --uninstall         stops that; the copies stay
#
# Copies: ~/.scalp-app/server_backups/server-YYYY-MM-DD.tar.gz, one a day, the newest 14 kept, readable by this user
# only. Each is unpacked and checked before an older one is removed. The secrets file (keys-YYYY-MM-DD.tar.gz.enc) is never removed and
# never unlocked on the disk. Restore: docs/BACKUPS.md, section 3.
#
# The server's address, user, key file and folders are read from the two deploy scripts. Nothing on the server is
# changed: it makes the copies in a temp folder, sends them and removes them. Not copied: the VPS backups and day logs
# kept there (their originals are on each VPS).
# =====================================================================
set -u
set -o pipefail
umask 077
export PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"      # launchd starts with a bare PATH

HERE="$(cd "$(dirname "$0")" && pwd)"
SELF="$HERE/$(basename "$0")"
LIC_DEPLOY="$HERE/deploy-license-server.command"
MON_DEPLOY="$HERE/../monitor_server/deploy-monitor.command"
DEST="$HOME/.scalp-app/server_backups"
KEEP=14
RESERVE_KB=$((3 * 1024 * 1024))                 # leave 3 GB free on this Mac
LABEL="com.scalp.server-backup"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
SCHEDULED=""
WITH_KEY=""

for a in "$@"; do
  case "$a" in
    --with-key) WITH_KEY=1 ;;
    --scheduled) SCHEDULED=1 ;;
    --install-schedule|--uninstall) ACTION="$a" ;;
    *) echo "Unknown option: $a. Options: --with-key, --install-schedule, --uninstall"; exit 2 ;;
  esac
done

# ── the daily run ─────────────────────────────────────────────────────
case "${ACTION:-}" in
  --install-schedule)
    mkdir -p "$DEST" "$HOME/Library/LaunchAgents" || exit 1
    python3 - "$PLIST" "$LABEL" "$SELF" "$DEST/schedule.log" <<'PY' || { echo "The daily copy was not set up."; exit 1; }
import plistlib, sys
path, label, script, log = sys.argv[1:]
with open(path, "wb") as f:
    plistlib.dump({"Label": label, "ProgramArguments": ["/bin/bash", script, "--scheduled"],
                   "StartCalendarInterval": {"Hour": 18, "Minute": 15}, "ProcessType": "Background",
                   "StandardOutPath": log, "StandardErrorPath": log}, f)
PY
    launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1
    if launchctl bootstrap "gui/$(id -u)" "$PLIST"; then
      echo "Daily copy set up: every day at 18:15 (or when the Mac next wakes), without the secrets. Stop it with --uninstall."
      exit 0
    fi
    rm -f "$PLIST"
    echo "The daily copy was not set up."; exit 1 ;;
  --uninstall)
    launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1
    rm -f "$PLIST"
    echo "Daily copy stopped. The copies made so far stay in $DEST"
    exit 0 ;;
esac

# ── ending without a copy ─────────────────────────────────────────────
fail() {
  echo "$(date '+%Y-%m-%d %H:%M') Server backup NOT made: $1"
  # On the daily run nobody reads this line: a Mac notification once the newest good copy is over 3 days old.
  if [ -n "$SCHEDULED" ] && [ -z "$(find "$DEST" -maxdepth 1 -name 'server-*' -mtime -3 2>/dev/null)" ]; then
    osascript -e 'display notification "No good copy of the licence server for 3 days. Run pull-backup.command to see why." with title "Scalp server backup"' >/dev/null 2>&1
  fi
  exit 1
}

# ── where the server is: the deploy scripts say (no second place to keep right) ──
from_file() { sed -n "s/^$2=\"\([^\"]*\)\".*/\1/p" "$1" 2>/dev/null | head -1; }
SRC="$LIC_DEPLOY"
DROPLET_IP="$(from_file "$LIC_DEPLOY" DROPLET_IP)"
[ -n "$DROPLET_IP" ] || { SRC="$MON_DEPLOY"; DROPLET_IP="$(from_file "$MON_DEPLOY" DROPLET_IP)"; }
SSH_USER="$(from_file "$SRC" SSH_USER)"
SSH_KEY="$(from_file "$SRC" SSH_KEY)"
SSH_KEY="${SSH_KEY/#\$HOME/$HOME}"; SSH_KEY="${SSH_KEY/#\~/$HOME}"
LIC_DIR="$(from_file "$LIC_DEPLOY" REMOTE_DIR)"
MON_DIR="$(from_file "$MON_DEPLOY" REMOTE_DIR)"
if [ -z "$DROPLET_IP" ] && [ -z "$SCHEDULED" ]; then
  printf "Server address: "; read -r DROPLET_IP
fi
[ -n "$DROPLET_IP" ] && [ -n "$SSH_USER" ] && [ -n "$LIC_DIR" ] && [ -n "$MON_DIR" ] \
  || fail "the server's address or folders were not found in the deploy scripts."

SSH=(ssh -o ConnectTimeout=15 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 -o StrictHostKeyChecking=accept-new)
[ -n "$SCHEDULED" ] && SSH+=(-o BatchMode=yes)          # nobody is there to answer a question
[ -n "$SSH_KEY" ] && SSH+=(-i "$SSH_KEY")

# ── the passphrase first, so that ssh has the terminal to itself ──────
PASS=""
if [ -n "$WITH_KEY" ]; then
  [ -z "$SCHEDULED" ] && { : </dev/tty; } 2>/dev/null || fail "--with-key needs you at the keyboard, to type a passphrase."
  printf "Passphrase for the secrets file (12 characters or more; without it the file can never be opened): " >/dev/tty
  IFS= read -rs PASS </dev/tty; echo >/dev/tty        # IFS=: spaces at the ends count, as they will for openssl
  printf "The same again: " >/dev/tty
  IFS= read -rs AGAIN </dev/tty; echo >/dev/tty
  [ "$PASS" = "$AGAIN" ] || fail "the two passphrases are not the same."
  [ "${#PASS}" -ge 12 ] || fail "the passphrase is shorter than 12 characters."
fi

mkdir -p "$DEST" && chmod 700 "$DEST" || fail "cannot write to $DEST"
FREE_KB="$(df -Pk "$DEST" | awk 'NR==2 {print $4}')"
[ "${FREE_KB:-0}" -gt "$RESERVE_KB" ] || fail "this Mac has less than 3 GB free."
find "$DEST" -maxdepth 1 -name '.partial-*' -mmin +120 -exec rm -rf {} + 2>/dev/null     # a run that was cut off
WORK="$(mktemp -d "$DEST/.partial-XXXXXX")" || fail "cannot write to $DEST"
trap 'rm -rf "$WORK"' EXIT

# ── on the server: SQLite's own backup (safe while the services write), checked, sent as one archive ──
"${SSH[@]}" "$SSH_USER@$DROPLET_IP" bash -s -- "$LIC_DIR" "$MON_DIR" >"$WORK/in.tar.gz" 2>"$WORK/err" <<'REMOTE'
set -eu
umask 077
LIC="$1"; MON="$2"
T="$(mktemp -d /var/tmp/scalp-pull.XXXXXX)"
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/server/license/data" "$T/server/monitor" "$T/server/system"
copy_db() {
  [ -f "$1" ] || { echo "$1 is not on the server" >&2; exit 3; }
  need=$(( $(du -k "$1" | cut -f1) * 3 + 524288 ))
  [ "$(df -Pk /var/tmp | awk 'NR==2 {print $4}')" -gt "$need" ] || { echo "the server's disk is nearly full" >&2; exit 4; }
  sqlite3 "$1" ".timeout 20000" ".backup '$2'"
  [ "$(sqlite3 "$2" 'PRAGMA journal_mode=DELETE; PRAGMA integrity_check;' | tail -1)" = "ok" ] || { echo "$1 fails SQLite's check" >&2; exit 5; }
}
copy_db "$LIC/licenses.db" "$T/server/license/licenses.db"
copy_db "$MON/monitor.db" "$T/server/monitor/monitor.db"
for f in notify_state.json data/engine_leases.json data/liveness.json; do
  [ ! -f "$LIC/$f" ] || cp "$LIC/$f" "$T/server/license/$f"
done
crontab -l >"$T/server/system/crontab.txt" 2>/dev/null || true
for f in /etc/systemd/system/scalp-license.service /etc/systemd/system/scalp-monitor.service /etc/caddy/Caddyfile; do
  [ ! -f "$f" ] || cp "$f" "$T/server/system/"
done
tar -C "$T" -czf - server
REMOTE
RC=$?
[ "$RC" -eq 0 ] || fail "$(tail -1 "$WORK/err" | cut -c1-200 | grep . || echo "the server did not answer (code $RC)")"

# ── on this Mac: unpack only plain files, check both databases, then put it in place ──
TODAY="$(date +%Y-%m-%d)"
python3 -I - "$WORK/in.tar.gz" "$WORK/new" "$DEST" "server-$TODAY.tar.gz" "$KEEP" >"$WORK/line" 2>"$WORK/err" <<'PY'
import os, re, shutil, sqlite3, sys, tarfile, zlib
from pathlib import Path
arc, new, dest, name, keep = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], int(sys.argv[5])
OK = re.compile(r"server/(license|monitor|system)(/[A-Za-z0-9_.-]+)*")


def stop(why):
    print(why, file=sys.stderr)
    sys.exit(1)


def rows(db, table):
    c = sqlite3.connect(str(db))
    try:
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            stop(f"{db.name} fails SQLite's check on this Mac")
        return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    except sqlite3.Error as e:
        stop(f"{db.name} cannot be read on this Mac ({e})")
    finally:
        c.close()


try:
    with tarfile.open(arc, "r:gz") as t:
        for m in t:
            if m.name == "server" and m.isdir():
                continue
            if not OK.fullmatch(m.name) or "/.." in m.name or "/secrets" in m.name or not (m.isfile() or m.isdir()):
                stop(f"unexpected file in the copy: {m.name[:80]}")
            if m.isfile():
                p = new / m.name[len("server/"):]
                p.parent.mkdir(parents=True, exist_ok=True)
                with open(p, "wb") as f:
                    shutil.copyfileobj(t.extractfile(m), f)
except (tarfile.TarError, zlib.error, EOFError, OSError) as e:
    stop(f"the copy did not arrive whole ({type(e).__name__})")
lic, users = rows(new / "license/licenses.db", "licenses"), rows(new / "monitor/monitor.db", "users")
if not lic or not users:
    stop("the copy has no licences or no Fleet Monitor users in it")
with open(arc, "rb+") as f:
    os.fsync(f.fileno())
os.replace(arc, dest / name)                    # the archive itself is the copy
kept = sorted((p for p in dest.iterdir() if re.fullmatch(r"server-\d{4}-\d{2}-\d{2}\.tar\.gz", p.name)), reverse=True)
for p in kept[keep:]:
    p.unlink()
mb = (dest / name).stat().st_size / 1e6
print(f"{lic} licences, {users} Fleet Monitor users, {mb:.1f} MB, checked; {min(len(kept), keep)} kept in {dest}")
PY
[ $? -eq 0 ] || fail "$(tail -1 "$WORK/err" | cut -c1-200)"
LINE="$(cat "$WORK/line")"

# ── the secrets, only when asked: from the server straight into the locked file ──
KEYLINE=""
if [ -n "$WITH_KEY" ]; then
  no_secrets() { echo "$(date '+%Y-%m-%d %H:%M') The databases were copied ($LINE), but NOT the secrets: $1"; exit 1; }
  LOCK=(openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -md sha256)
  "${SSH[@]}" "$SSH_USER@$DROPLET_IP" tar -C / -czf - "${LIC_DIR#/}/secrets" "${MON_DIR#/}/secrets" 2>"$WORK/err" \
    | "${LOCK[@]}" -salt -out "$WORK/keys.enc" -pass fd:3 3< <(printf '%s' "$PASS") \
    || no_secrets "the server did not send them."
  "${LOCK[@]}" -d -in "$WORK/keys.enc" -pass fd:3 3< <(printf '%s' "$PASS") 2>/dev/null | tar -tzf - 2>/dev/null | grep 'secrets/private_key.pem$' >/dev/null \
    || no_secrets "the locked file could not be read back."
  mv -f "$WORK/keys.enc" "$DEST/keys-$TODAY.tar.gz.enc"
  KEYLINE="; secrets locked in keys-$TODAY.tar.gz.enc"
fi
echo "$(date '+%Y-%m-%d %H:%M') Server backup ok: $LINE$KEYLINE"
