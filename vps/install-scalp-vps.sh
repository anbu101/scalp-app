#!/usr/bin/env bash
# vps/install-scalp-vps.sh — ── VPS_UPDATER_20261208 ── (TD-171)
#                            ── VPS_SSH_FALLBACK_20261208 ── (DEF-141) SSH check failure restores the old file
#                            ── VPS_PIN_BACKUP_20261208 ── (TD-174) Min App Ver release; nightly backups
#                            ── VPS_ONBOARD_FLAGS_20261215 ── (TD-230) --ts-authkey / --hostname / --license-key
# Installs Scalp Terminal on a fresh Ubuntu 22.04 / 24.04 VPS (x86_64), or
# repairs / migrates an existing install. Safe to run again.
#
#   curl -fsSL https://github.com/anbu101/scalp-releases/releases/latest/download/install-scalp-vps.sh | sudo bash
#
# What it does (each step is skipped when already done):
#   packages (python3.10 via deadsnakes, python3-cryptography, ufw, …), timezone
#   Asia/Kolkata, user `scalp`; security: unattended security updates with
#   automatic reboot OFF, ufw (SSH open; app port 47321 only on tailscale0),
#   key-only SSH (only when a key is already installed); Tailscale (asks you to
#   sign in), Funnel for the Kite callback only; the signed Min App Ver release
#   (read from the licence server; a re-run keeps a newer one) in
#   /home/scalp/releases/<version>, `current` symlink, systemd units scalp.service
#   + scalp-updater.path/.service, the `scalp-update` command; nightly data
#   backups (scalp-backup.timer, 16:30 IST, /home/scalp/backups, newest 14 kept).
#
# Options:
#   --version V            install release V instead of the Min App Ver release
#   --tarball F --sig F    install a local release file (testing); --pubkey F for a test key
#   --no-harden            skip ufw / SSH / unattended-upgrades changes
#   --no-tailscale         skip Tailscale and Funnel (the UI is then unreachable until you add it)
#   --ts-authkey K         sign in to Tailscale with a one-use auth key: no link to open (unattended installs)
#   --hostname N           the server's Tailscale machine name, e.g. scalp-ravi (lowercase letters, digits, hyphens)
#   --license-key K        activate the licence SCLP-XXXX-XXXX-XXXX once the app answers, then restart it once
#   --uninstall            remove the service, units, releases and command (keeps ~/.scalp-app data)
set -euo pipefail

FENCE="VPS_UPDATER_20261208"
REPO="https://github.com/anbu101/scalp-releases/releases"
APP_USER="scalp"
HOME_DIR="/home/${APP_USER}"
PORT=47321
VERSION=""; TARBALL=""; SIG=""; PUBKEY=""; HARDEN=1; TAILSCALE=1; UNINSTALL=0
TS_AUTHKEY=""; TS_HOSTNAME=""; LICENSE_KEY=""   # VPS_ONBOARD_FLAGS_20261215

while [ $# -gt 0 ]; do
  case "$1" in
    --version) VERSION="${2#v}"; shift 2 ;;
    --tarball) TARBALL="$(readlink -f "$2")"; shift 2 ;;
    --sig) SIG="$(readlink -f "$2")"; shift 2 ;;
    --pubkey) PUBKEY="$(readlink -f "$2")"; shift 2 ;;
    --no-harden) HARDEN=0; shift ;;
    --no-tailscale) TAILSCALE=0; shift ;;
    --ts-authkey) TS_AUTHKEY="$2"; shift 2 ;;
    --hostname) TS_HOSTNAME="$2"; shift 2 ;;
    --license-key) LICENSE_KEY="$2"; shift 2 ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

say()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
ok()   { printf '   \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '   \033[33m!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run as root (sudo bash install-scalp-vps.sh)"
[ "$(uname -m)" = "x86_64" ] || die "only x86_64 servers are supported"
# read os-release in a subshell: it defines VERSION, which is our --version
OS_ID="$(. /etc/os-release && echo "${ID:-}")"
OS_VER="$(. /etc/os-release && echo "${VERSION_ID:-}")"
case "${OS_ID}:${OS_VER}" in
  ubuntu:22.04|ubuntu:24.04) ;;
  *) warn "tested on Ubuntu 22.04 / 24.04; this is ${OS_ID} ${OS_VER}" ;;
esac
if [ -n "$TARBALL" ] && [ -z "$SIG" ]; then die "--tarball needs --sig"; fi
# ── VPS_ONBOARD_FLAGS_20261215 (TD-230): the unattended-onboarding flags are checked before anything runs ──
if [ -n "$TS_HOSTNAME" ] && ! printf '%s' "$TS_HOSTNAME" | grep -qE '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$'; then
  die "--hostname must be lowercase letters, digits and hyphens (for example scalp-ravi): ${TS_HOSTNAME}"
fi
if [ -n "$LICENSE_KEY" ]; then
  LICENSE_KEY="$(printf '%s' "$LICENSE_KEY" | tr '[:lower:]' '[:upper:]')"
  printf '%s' "$LICENSE_KEY" | grep -qE '^SCLP(-[A-Z0-9]{4}){3}$' || die "--license-key must look like SCLP-XXXX-XXXX-XXXX"
fi
if [ "$TAILSCALE" = 0 ] && { [ -n "$TS_AUTHKEY" ] || [ -n "$TS_HOSTNAME" ]; }; then
  warn "--no-tailscale given: --ts-authkey / --hostname are ignored"
fi

# ── uninstall ─────────────────────────────────────────────────────────
if [ "$UNINSTALL" = 1 ]; then
  say "Removing Scalp Terminal (data in ${HOME_DIR}/.scalp-app is kept)"
  systemctl disable --now scalp-updater.path scalp.service scalp-backup.timer 2>/dev/null || true
  rm -f /etc/systemd/system/scalp.service /etc/systemd/system/scalp-updater.service \
        /etc/systemd/system/scalp-updater.path /usr/local/bin/scalp-update \
        /etc/systemd/system/scalp-backup.service /etc/systemd/system/scalp-backup.timer \
        /usr/local/bin/scalp-backup
  systemctl daemon-reload
  if command -v tailscale >/dev/null 2>&1; then
    tailscale funnel --https=443 --set-path=/zerodha/callback off >/dev/null 2>&1 || true
  fi
  rm -rf "${HOME_DIR}/releases" "${HOME_DIR}/venvs" "${HOME_DIR}/current"
  ok "removed. To delete the data too: rm -rf ${HOME_DIR}/.scalp-app (licence, Kite login, trades)"
  ok "nightly backups kept in ${HOME_DIR}/backups"
  exit 0
fi

# ── packages ──────────────────────────────────────────────────────────
say "Packages"
export DEBIAN_FRONTEND=noninteractive
NEED=""
for p in curl ca-certificates python3 python3-cryptography lsof ufw unattended-upgrades; do
  dpkg -s "$p" >/dev/null 2>&1 || NEED="$NEED $p"
done
if ! command -v python3.10 >/dev/null 2>&1 || ! dpkg -s python3.10-venv >/dev/null 2>&1; then
  if [ "${OS_VER}" != "22.04" ] && ! grep -rqs deadsnakes /etc/apt/sources.list.d/; then
    apt-get update -q
    apt-get install -y -q software-properties-common
    add-apt-repository -y ppa:deadsnakes/ppa
  fi
  NEED="$NEED python3.10 python3.10-venv"
fi
if [ -n "$NEED" ]; then
  apt-get update -q
  # shellcheck disable=SC2086
  apt-get install -y -q $NEED
fi
ok "python3.10 $(python3.10 -c 'import sys;print(sys.version.split()[0])'), system python3 with cryptography"

timedatectl set-timezone Asia/Kolkata 2>/dev/null || true
timedatectl set-ntp true 2>/dev/null || true
ok "timezone $(timedatectl show -p Timezone --value 2>/dev/null || echo '?')"

  # >>> ipv4-preference  (KITE_IPV4_20261215, DEF-174)
  # Kite Connect whitelists this VPS by its IPv4. A box that also has a public IPv6 reaches api.kite.trade over
  # IPv6 first and Zerodha refuses the order ("IP … is not allowed to place orders for this app"). Prefer IPv4 for
  # outbound connections (glibc getaddrinfo). Idempotent; a backup of the file is kept. Not skipped by --no-harden.
GAI="${SCALP_GAI_CONF:-/etc/gai.conf}"
if grep -qE '^precedence ::ffff:0:0/96 +100' "$GAI" 2>/dev/null; then
  ok "IPv4 preferred for outbound connections (already set in ${GAI})"
else
  if [ -f "$GAI" ] && [ ! -f "${GAI}.bak-KITE_IPV4_20261215" ]; then cp "$GAI" "${GAI}.bak-KITE_IPV4_20261215"; fi
  printf '\n# KITE_IPV4_20261215: prefer IPv4 for outbound connections — Kite Connect whitelists this VPS by its IPv4;\n# over IPv6 Zerodha refuses orders (IC_V4 LIVE entry, 15 Dec 2026). Written by install-scalp-vps.sh.\nprecedence ::ffff:0:0/96  100\n' >> "$GAI"
  ok "IPv4 preferred for outbound connections (${GAI}) — Kite's IP whitelist holds the IPv4; restart the app if it was running"
fi
  # <<< ipv4-preference

if ! id "$APP_USER" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" "$APP_USER" >/dev/null
  ok "user ${APP_USER} created"
else
  ok "user ${APP_USER} exists"
fi

# ── security ──────────────────────────────────────────────────────────
if [ "$HARDEN" = 1 ]; then
  say "Security"
  cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
  cat > /etc/apt/apt.conf.d/52scalp-unattended <<'EOF'
// Scalp: security updates on, but never reboot by itself (it could land in market hours).
Unattended-Upgrade::Automatic-Reboot "false";
EOF
  ok "security updates on, automatic reboot off"

  ufw default deny incoming >/dev/null
  ufw default allow outgoing >/dev/null
  ufw allow OpenSSH >/dev/null
  ufw allow in on tailscale0 to any port "$PORT" proto tcp >/dev/null
  ufw --force enable >/dev/null
  ok "firewall: SSH open; port ${PORT} only over Tailscale"

  # >>> ssh-hardening — VPS_SSH_FALLBACK_20261208 (DEF-141); vps/test_vps_update.py runs this block
  # If `sshd -t` fails, put back the hardening file that was there before. Deleting it would let
  # 50-cloud-init.conf's "PasswordAuthentication yes" win again (sshd takes the first value it reads).
  SSHD_DIR="${SCALP_SSHD_DIR:-/etc/ssh/sshd_config.d}"
  KEYS=0
  for f in ${SCALP_SSH_KEY_FILES:-/root/.ssh/authorized_keys /home/*/.ssh/authorized_keys}; do
    if [ -s "$f" ] && grep -qE '^(ssh-|ecdsa-|sk-)' "$f"; then KEYS=1; fi
  done
  if [ "$KEYS" = 1 ]; then
    HARDEN_CONF="${SSHD_DIR}/00-scalp-hardening.conf"
    HARDEN_PREV=""
    if [ -e "$HARDEN_CONF" ]; then
      HARDEN_PREV="$(mktemp)"
      cp -p "$HARDEN_CONF" "$HARDEN_PREV"
    fi
    cat > "$HARDEN_CONF" <<'EOF'
# Scalp: key-only SSH
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
EOF
    if sshd -t 2>/dev/null; then
      systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || true
      ok "SSH: keys only"
    elif [ -n "$HARDEN_PREV" ]; then
      cp -p "$HARDEN_PREV" "$HARDEN_CONF"
      warn "SSH config test failed — put the previous ${HARDEN_CONF} back; SSH unchanged. See: sshd -t"
    else
      rm -f "$HARDEN_CONF"
      warn "SSH config test failed — left SSH unchanged (password login may be on). See: sshd -t"
    fi
    if [ -n "$HARDEN_PREV" ]; then rm -f "$HARDEN_PREV"; fi
  else
    warn "no SSH key installed yet — password login left ON. Add your key, then run this again."
  fi
  # <<< ssh-hardening
fi

# ── Tailscale ─────────────────────────────────────────────────────────
TS_NAME=""
if [ "$TAILSCALE" = 1 ]; then
  say "Tailscale"
  if ! command -v tailscale >/dev/null 2>&1; then
    curl -fsSL https://tailscale.com/install.sh | sh
  fi
  # >>> tailscale-signin — VPS_ONBOARD_FLAGS_20261215 (TD-230); vps/test_vps_update.py runs this block
  # --ts-authkey signs the server in without anyone opening a link (unattended onboarding from the
  # droplet); --hostname names it on the tailnet. On a server already signed in only the name is set.
  if ! tailscale status >/dev/null 2>&1; then
    if [ -n "$TS_AUTHKEY" ]; then
      # shellcheck disable=SC2086
      tailscale up --authkey="$TS_AUTHKEY" ${TS_HOSTNAME:+--hostname=$TS_HOSTNAME} \
        || die "tailscale up with the auth key failed (key expired or already used?) — make a new one and run this again"
      ok "signed in to the tailnet with the auth key${TS_HOSTNAME:+ as ${TS_HOSTNAME}}"
    else
      echo "   Sign this server in to YOUR tailnet: open the link below on your Mac/phone."
      # shellcheck disable=SC2086
      tailscale up ${TS_HOSTNAME:+--hostname=$TS_HOSTNAME}
    fi
  elif [ -n "$TS_HOSTNAME" ]; then
    tailscale set --hostname="$TS_HOSTNAME" && ok "Tailscale machine name set to ${TS_HOSTNAME}"
  fi
  # <<< tailscale-signin
  EXIT_NODE="$(tailscale status --json | python3 -c 'import json,sys;d=json.load(sys.stdin);print((d.get("ExitNodeStatus") or {}).get("ID",""))')"
  [ -z "$EXIT_NODE" ] || die "this server uses a Tailscale exit node: Kite would see the wrong IP. Turn it off: tailscale set --exit-node="
  TS_NAME="$(tailscale status --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
  ok "on the tailnet as ${TS_NAME}"
fi

# ── the release ───────────────────────────────────────────────────────
say "Scalp Terminal release"
LEGACY=0
if [ -d "${HOME_DIR}/app/backend" ] && [ ! -L "${HOME_DIR}/current" ]; then
  LEGACY=1
  warn "found a hand-made install in ${HOME_DIR}/app — moving it to the managed layout"
fi

# >>> min-app-ver (VPS_PIN_BACKUP_20261208, TD-174): no --version = the Min App Ver release,
# never simply the newest published one; a re-run keeps an install already at or above it.
if [ -z "$VERSION" ] && [ -z "$TARBALL" ]; then
  MINV=""
  for u in ${SCALP_LICENSE_SERVER:-https://139-59-8-202.sslip.io:8443 http://139.59.8.202:9100}; do
    MINV="$(curl -fsS --max-time 15 "${u%/}/min_version" 2>/dev/null \
      | python3 -c 'import sys,json; print(str(json.load(sys.stdin).get("min_version") or "").strip().lstrip("v"))' \
      2>/dev/null)" || MINV=""
    [ -n "$MINV" ] && break
  done
  [ -n "$MINV" ] || die "could not read Min App Ver from the licence server (or it is not set): try again, or pass --version V"
  CURV=""
  if [ -L "${HOME_DIR}/current" ]; then CURV="$(basename "$(readlink -f "${HOME_DIR}/current")")"; fi
  if [ -n "$CURV" ] && [ "$(printf '%s\n%s\n' "$MINV" "$CURV" | sort -V | tail -1)" = "$CURV" ]; then
    VERSION="$CURV"; ok "keeping v${CURV} (Min App Ver is v${MINV})"
  else
    VERSION="$MINV"; ok "Min App Ver: v${VERSION}"
  fi
fi
# <<< min-app-ver

HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || echo /nonexistent)"
UPD="$(mktemp -d)/scalp_vps_update.py"
if [ -f "${HERE}/scalp_vps_update.py" ]; then
  cp "${HERE}/scalp_vps_update.py" "$UPD"
elif [ -n "$VERSION" ]; then
  curl -fsSL "${REPO}/download/v${VERSION}/scalp_vps_update.py" -o "$UPD"
else
  curl -fsSL "${REPO}/latest/download/scalp_vps_update.py" -o "$UPD"
fi
chmod 755 "$(dirname "$UPD")"; chmod 644 "$UPD"

ARGS=(install --no-restart)
[ -n "$VERSION" ] && ARGS+=(--version "$VERSION")
if [ -n "$TARBALL" ]; then
  cp "$TARBALL" "$(dirname "$UPD")/release.tar.gz"; cp "$SIG" "$(dirname "$UPD")/release.sig"
  ARGS+=(--tarball "$(dirname "$UPD")/release.tar.gz" --sig "$(dirname "$UPD")/release.sig")
  if [ -n "$PUBKEY" ]; then cp "$PUBKEY" "$(dirname "$UPD")/pubkey"; ARGS+=(--pubkey "$(dirname "$UPD")/pubkey"); fi
  chmod 644 "$(dirname "$UPD")"/release.* "$(dirname "$UPD")"/pubkey 2>/dev/null || true
fi
runuser -u "$APP_USER" -- env HOME="$HOME_DIR" python3 "$UPD" "${ARGS[@]}"
rm -rf "$(dirname "$UPD")"
CUR="$(basename "$(readlink -f "${HOME_DIR}/current")")"
ok "v${CUR} in ${HOME_DIR}/releases/${CUR}"

# ── systemd ───────────────────────────────────────────────────────────
say "Service"
cat > /etc/systemd/system/scalp.service <<EOF
# ${FENCE}: written by install-scalp-vps.sh
[Unit]
Description=Scalp Terminal
Wants=network-online.target
After=network-online.target tailscaled.service

[Service]
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${HOME_DIR}/current
Environment=SCALP_ENV=desktop
Environment=SCALP_HOST=0.0.0.0
Environment=SCALP_PORT=${PORT}
Environment=SCALP_SUPERVISED=systemd
Environment=TZ=Asia/Kolkata
Environment=PYTHONUNBUFFERED=1
ExecStart=${HOME_DIR}/current/venv/bin/python backend/main.py
Restart=always
RestartSec=5
TimeoutStopSec=30
LimitNOFILE=8192

[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/scalp-updater.service <<EOF
# ${FENCE}: runs one update the app asked for (Install update in the banner)
[Unit]
Description=Scalp Terminal updater

[Service]
Type=oneshot
User=${APP_USER}
Group=${APP_USER}
Environment=HOME=${HOME_DIR}
Environment=SCALP_PORT=${PORT}
ExecStart=/usr/bin/python3 ${HOME_DIR}/current/vps/scalp_vps_update.py serve-request
TimeoutStartSec=45min
EOF
cat > /etc/systemd/system/scalp-updater.path <<EOF
# ${FENCE}: the app writes this file to ask for an update
[Unit]
Description=Scalp Terminal update requests

[Path]
PathExists=${HOME_DIR}/.scalp-app/vps/update-request.json
Unit=scalp-updater.service

[Install]
WantedBy=multi-user.target
EOF
cat > /usr/local/bin/scalp-update <<EOF
#!/bin/sh
# ${FENCE}: scalp-update check | install [--version V] | rollback | status
if [ "\$(id -u)" -eq 0 ]; then
  exec runuser -u ${APP_USER} -- env HOME=${HOME_DIR} python3 ${HOME_DIR}/current/vps/scalp_vps_update.py "\$@"
fi
exec python3 ${HOME_DIR}/current/vps/scalp_vps_update.py "\$@"
EOF
chmod 755 /usr/local/bin/scalp-update
# ── VPS_PIN_BACKUP_20261208: nightly data backup after the close (TD-174) ──
cat > /etc/systemd/system/scalp-backup.service <<EOF
# ${FENCE} / VPS_PIN_BACKUP_20261208: copies ~/.scalp-app (without backtest/) to ~/backups
[Unit]
Description=Scalp Terminal data backup

[Service]
Type=oneshot
User=${APP_USER}
Group=${APP_USER}
Environment=HOME=${HOME_DIR}
Nice=10
IOSchedulingClass=idle
ExecStart=/usr/bin/python3 ${HOME_DIR}/current/vps/scalp_vps_backup.py run
TimeoutStartSec=30min
EOF
cat > /etc/systemd/system/scalp-backup.timer <<EOF
# ${FENCE} / VPS_PIN_BACKUP_20261208: every evening after the market closes (missed runs catch up at boot)
[Unit]
Description=Scalp Terminal nightly data backup

[Timer]
OnCalendar=*-*-* 16:30:00 Asia/Kolkata
Persistent=true
RandomizedDelaySec=5min

[Install]
WantedBy=timers.target
EOF
cat > /usr/local/bin/scalp-backup <<EOF
#!/bin/sh
# VPS_PIN_BACKUP_20261208: scalp-backup run | list | status
if [ "\$(id -u)" -eq 0 ]; then
  exec runuser -u ${APP_USER} -- env HOME=${HOME_DIR} python3 ${HOME_DIR}/current/vps/scalp_vps_backup.py "\$@"
fi
exec python3 ${HOME_DIR}/current/vps/scalp_vps_backup.py "\$@"
EOF
chmod 755 /usr/local/bin/scalp-backup
install -d -m 700 -o "$APP_USER" -g "$APP_USER" "${HOME_DIR}/backups"
install -d -o "$APP_USER" -g "$APP_USER" "${HOME_DIR}/.scalp-app" "${HOME_DIR}/.scalp-app/vps"
systemctl daemon-reload
systemctl enable scalp.service scalp-updater.path >/dev/null 2>&1
systemctl enable --now scalp-backup.timer >/dev/null 2>&1
systemctl restart scalp-updater.path
systemctl restart scalp.service
ok "scalp.service (re)started on v${CUR}"
if [ -f "${HOME_DIR}/current/vps/scalp_vps_backup.py" ]; then
  ok "nightly backups at 16:30 IST into ${HOME_DIR}/backups (newest 14 kept)"
else
  warn "v${CUR} has no backup script yet: nightly backups start once it is updated to a later release"
fi

if [ "$LEGACY" = 1 ]; then
  STAMP="$(date +%Y%m%d)"
  mv "${HOME_DIR}/app" "${HOME_DIR}/app.legacy-${STAMP}"
  [ -d "${HOME_DIR}/venv" ] && mv "${HOME_DIR}/venv" "${HOME_DIR}/venv.legacy-${STAMP}"
  ok "old install kept as ${HOME_DIR}/app.legacy-${STAMP} (delete it once the new one has run well)"
fi

# ── Funnel: the Kite callback only ────────────────────────────────────
if [ "$TAILSCALE" = 1 ]; then
  tailscale funnel --bg --https=443 --set-path=/zerodha/callback \
    "http://127.0.0.1:${PORT}/zerodha/callback" >/dev/null
  ok "Funnel publishes only /zerodha/callback"
fi

say "Waiting for the app to answer"
if runuser -u "$APP_USER" -- env HOME="$HOME_DIR" python3 "${HOME_DIR}/current/vps/scalp_vps_update.py" \
     wait-healthy --version "$CUR" --timeout 180 >/dev/null; then
  ok "healthy on v${CUR}"
else
  warn "not answering yet — look at: journalctl -u scalp -n 50"
fi

# >>> license-activate — VPS_ONBOARD_FLAGS_20261215 (TD-230); vps/test_vps_update.py runs this block
# Writing license_key.txt alone would not do: the licence server answers heartbeats for a key only
# after /activate bound it to this machine. So activate through the running app's own endpoint, then
# restart it once: strategies launch at app start from the licence it has (docs/VPS_MODE.md, 2a).
if [ -n "$LICENSE_KEY" ]; then
  say "Licence"
  LIC_DIR="${HOME_DIR}/.scalp-app/license"
  if [ "$(cat "${LIC_DIR}/license_key.txt" 2>/dev/null)" = "$LICENSE_KEY" ] && [ -s "${LIC_DIR}/token.jwt" ]; then
    ok "licence ${LICENSE_KEY} already activated on this server"
  else
    LIC_OUT="$(curl -fsS --max-time 20 -H 'Content-Type: application/json' -d "{\"key\":\"${LICENSE_KEY}\"}" \
      "${SCALP_APP_API:-http://127.0.0.1:${PORT}}/system/license/activate" 2>/dev/null \
      || echo '{"status":"error","message":"the app did not answer"}')"
    LIC_STATUS="$(printf '%s' "$LIC_OUT" | python3 -c 'import sys,json; print(json.load(sys.stdin).get("status",""))' 2>/dev/null || echo error)"
    LIC_MSG="$(printf '%s' "$LIC_OUT" | python3 -c 'import sys,json; print(json.load(sys.stdin).get("message",""))' 2>/dev/null || true)"
    if [ "$LIC_STATUS" = "ok" ]; then
      ok "licence activated — restarting the app so the licensed strategies start"
      systemctl restart scalp.service
      if runuser -u "$APP_USER" -- env HOME="$HOME_DIR" python3 "${HOME_DIR}/current/vps/scalp_vps_update.py" \
           wait-healthy --version "$CUR" --timeout 180 >/dev/null; then
        ok "healthy and licensed on v${CUR}"
      else
        warn "not answering yet after the restart — look at: journalctl -u scalp -n 50"
      fi
    else
      warn "licence NOT activated (${LIC_STATUS}: ${LIC_MSG:-no message}) — enter the key in the app, or run this again with --license-key"
    fi
  fi
fi
# <<< license-activate

IP="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}')"
say "Done"
[ -n "$TS_NAME" ] && echo "   Open the app:          http://${TS_NAME%%.*}:${PORT}   (any device on your tailnet)"
[ -n "$TS_NAME" ] && echo "   Kite redirect URL:     https://${TS_NAME}/zerodha/callback"
echo "   Kite IP whitelist:     ${IP:-<the server public IP>}   (only when this server places LIVE orders)"
[ -n "$LICENSE_KEY" ] || echo "   Licence:               enter the key in the app, or run this again with --license-key SCLP-…"
echo "   Updates:               the app's banner (Update & Restart), or: sudo scalp-update install"
echo "   Backups:               nightly 16:30 IST in ${HOME_DIR}/backups   ·   sudo scalp-backup list"
echo "   Logs:                  journalctl -u scalp -f   ·   ${HOME_DIR}/.scalp-app/logs/"
