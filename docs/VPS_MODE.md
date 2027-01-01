<!-- VPS_MODE_DOC_20261129 -->
# VPS mode: running Scalp Terminal on a Linux VPS

**Status (8 Dec 2026): Phase 0 pilot running** on Dhivakar's VPS, in PAPER, beside his LIVE Mac
(section 2a). Researched and container-tested 29 Nov. QA Register **TD-135**.
**Phases 1–3 built 8 Dec 2026** (VPS_UPDATER_20261208, TD-171): one-command installer, Restart App
under systemd, one-click signed updates with rollback (section 10a). The first Linux package comes
with the next release built with the `[linux]` marker; the pilot then moves onto the installer.
**── VPS_PILOT_INSTALLER_20261208 ── 8 Dec 15:32 IST: v12.0.52 carried the first Linux package and the
pilot moved onto the installer** (section 2a, "Moved onto the installer").
**One-engine guard built 8 Dec 2026** (ENGINE_LEASE_20261208, TD-172): one LIVE engine per Zerodha
account, through the licence server (section 10, phase 4). Works once the licence server is deployed.
**── VPS_PIN_BACKUP_20261208 ── (TD-174) Updates pinned and nightly backups built 8 Dec 2026:** the
installer, `scalp-update install` and the banner all install the **Min App Ver** release, never simply
the newest published one (section 10a); the data is backed up every evening (section 10b, phase 6).
This file holds everything found so far, so the work can resume from here.
A plain-language version for users is in `docs/vps/Scalp_Terminal_on_a_VPS.pdf`. Its source is
`docs/vps/vps_explainer.html`. To rebuild the PDF after editing it:
`"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --no-pdf-header-footer --print-to-pdf=docs/vps/Scalp_Terminal_on_a_VPS.pdf "file://$PWD/docs/vps/vps_explainer.html"`.
Keep the two in step with this file when facts change.

---

## 1. The idea in one paragraph

Today each user runs Scalp Terminal on their own Mac or Windows PC, and orders reach Kite
through a relay droplet that has the static IP SEBI requires. In "VPS mode" the whole app
(backend, engines, UI) runs on a rented Linux server in a data centre instead. That server has
its own fixed IP, so it needs no relay. The user opens the UI from their Mac, PC or phone over
Tailscale. Their Mac no longer has to stay awake and online during market hours.

---

## 2. Where we stopped

| Done | Not done |
|---|---|
| Read Hostinger's VPS plans (section 3) | Orders from the VPS (the pilot is PAPER only) |
| Built and booted the app on Ubuntu 24.04 x86_64 in a local container from clean git HEAD (section 5) | A full trading day's CPU/RAM; a week of PAPER compared with the Mac |
| Read the code paths that matter on a VPS (section 6) | Phases 4–6 (section 10) |
| Wrote this plan and TD-135 | Desktop "Remote mode" (section 10, phase 4) |
| **8 Dec:** one-engine guard built (phase 4, ENGINE_LEASE_20261208); licence server deployed | Desktop "Remote mode" (phase 4); migration tool (phase 5) |
| **8 Dec:** updates pinned to Min App Ver (TD-173, TD-174); nightly backups (phase 6, section 10b) | Fleet Monitor alert when a VPS goes silent (the backup alert is built, 10c) |
| **8 Dec:** off-server copy of each VPS's backup on the licence droplet, overdue alert (10c, TD-175) | |
| **8 Dec:** bought a KVM 2 in India for Dhivakar; set it up by hand; licence activated, Kite login and live feed work on Linux (section 2a) | Cut-over of Dhivakar from his Mac (section 11) |
| **8 Dec:** phases 1–3 built: installer, restart under systemd, signed updates with rollback (section 10a) | Deleting the pilot's `*.legacy-20261208` folders once it has run well for a few days |
| **8 Dec 15:32:** pilot moved onto the installer (v12.0.52, section 2a) | |

**Next step when we resume:** finish the Phase 0 pilot (section 2a): compare a week of VPS PAPER
with his Mac, then decide on the weekend cut-over.

---

## 2a. Phase 0 pilot log: Dhivakar's VPS (started 8 Dec 2026)

**Why him first:** his Mac on home Wi-Fi has had feed stalls (router IP clash, antivirus).
**Rule for the whole pilot:** his Mac stays LIVE and untouched. The VPS runs PAPER only, so two
engines never place orders on the same Kite account.

**Server.** Hostinger KVM 2, India data centre, 12 months, about ₹13,155 with tax.
Ubuntu 24.04.5, 2 vCPU (AMD EPYC), 7.8 GB RAM, 96 GB disk. No Hostinger extras (no Monarx,
no Docker manager, no domain). The public IP and SSH details are in Anbu's notes, not in git.

**Hardening (by hand, over SSH as root):**
- Key-only SSH: `/etc/ssh/sshd_config.d/00-scalp-hardening.conf` (no passwords, root by key only).
  Anbu's and Dhivakar's keys only.
- `ufw`: deny incoming; allow SSH; allow 47321/tcp **on `tailscale0` only**.
- Security updates: `unattended-upgrades`, with automatic reboot **off**
  (`/etc/apt/apt.conf.d/52scalp-unattended`), so the server never restarts by itself in market hours.
- Timezone Asia/Kolkata.
- Tailscale on **Dhivakar's** tailnet as `scalp-vps` (MagicDNS `scalp-vps.<tailnet>.ts.net`).
  No exit node. Anbu's Mac is not on that tailnet, so Anbu reaches the server by SSH to its
  public IP.

**App (v12.0.50, fresh install: no data copied from his Mac, no `relay_config.json`):**
- User `scalp`; code in `/home/scalp/app` (`backend/` and a `frontend/build` made on Anbu's Mac
  from a clean `main`, copied with rsync); Python 3.10 venv in `/home/scalp/venv` (deadsnakes PPA);
  data in `/home/scalp/.scalp-app`.
- systemd `/etc/systemd/system/scalp.service`: `User=scalp`, `WorkingDirectory=/home/scalp/app`,
  `SCALP_ENV=desktop`, `SCALP_HOST=0.0.0.0`, `SCALP_PORT=47321`, `TZ=Asia/Kolkata`,
  `ExecStart=/home/scalp/venv/bin/python backend/main.py`, `Restart=always`, `RestartSec=5`,
  `LimitNOFILE=8192`, after `tailscaled`. Survived a reboot test.
  `Restart=always` is there so the in-app Restart button comes back up (phase 2); not yet tried from the UI.
- Funnel publishes only the Kite callback:
  `tailscale funnel --bg --https=443 --set-path=/zerodha/callback http://127.0.0.1:47321/zerodha/callback`.
  Checked from the internet: the callback answers, every other path is 404, public 47321 is closed.
- Dhivakar opens the UI at `http://scalp-vps:47321` from any device on his tailnet.

**Kite.** A **separate** Kite Connect app "Scalp-vps" (₹500 of credits) with redirect
`https://scalp-vps.<tailnet>.ts.net/zerodha/callback` and **no IP whitelist**. His existing app,
redirect and whitelist are untouched, so his LIVE Mac carries on as before. Having no whitelist is a
safety net: Kite refuses orders from the VPS even if a mode were set to LIVE by mistake.

**Licence and fleet.** Its own ADMIN licence ("Dhivakar VPS"), not his Mac's key; added to the fleet.
SCALP_V1 was removed from it (DEF-137 had hidden the Save button; fixed and deployed 8 Dec).

**What we learnt on day 1:**
- **India latency:** Kite ticker connects in about 3.5 ms from the VPS, against 60–130 ms from
  Anbu's home; the Kite API answers in about 2 ms against about 76 ms.
- **Activate the licence before relying on strategies:** strategies launch only at app start, so ones
  not licensed at boot are skipped until a restart. On day 1 the app started before activation and
  showed "TSG engine down" until it was restarted.
- **A licence change needs two restarts:** at boot the app launches strategies from the licence it has
  saved on disk, and fetches the new one from the server just afterwards. After changing a licence's
  strategies: restart, wait a minute, restart again.
- **Fleet Monitor stays idle until the licence is activated;** then the VPS reports like any machine.
- **Footer MTM is per account:** the VPS footer showed his Mac's LIVE P&L, because both read the same
  Kite account's positions. Broker-touching jobs (EOD square-off, GTT reconciler, TMA2 GTT sweep)
  only act on their own strategy state, so the PAPER VPS does not touch the Mac's trades.
- **Resources (11:15, strategies running, market open):** app about 455 MB RSS, 0.8 GB used of 7.9 GB,
  load 0.07 on 2 vCPU.
- **Updates** were by hand (rsync + `systemctl restart scalp`) until 8 Dec 15:32; now through the
  installer's updater (below).

**Moved onto the installer (8 Dec 2026, 15:32 IST, after market close):**
- Ran the released v12.0.52 `install-scalp-vps.sh --version 12.0.52` (checksum matched the committed
  copy). It found the hand-made install and moved it aside: `/home/scalp/app.legacy-20261208` and
  `/home/scalp/venv.legacy-20261208`. The old unit was saved first as
  `/root/scalp.service.pre-installer-20261208`. Log: `/root/install-20261208.log`. Took about a minute.
- Now: `/home/scalp/releases/12.0.52` with `current` pointing at it, the installer's
  `scalp.service` (`SCALP_SUPERVISED=systemd`) and `scalp-updater.path`, and `scalp-update`.
- Checked: `/health` ok, `/system/version` 12.0.52, licence VALID with the same strategies as before
  (IC_V2, TMA_V2, VET_V1, TSG_V1 in PAPER), Kite session restored by itself, UI over Tailscale, Funnel
  answers only the callback, public 47321 closed, `/api/vps/update` says supervised, `scalp-update
  status` / `check` agree (latest 12.0.52). Data in `~/.scalp-app` untouched.
- Rollback, if ever needed: `systemctl stop scalp`, move the two `*.legacy-20261208` folders back to
  `app` / `venv`, put the saved unit back in `/etc/systemd/system/scalp.service`, `systemctl
  daemon-reload && systemctl start scalp`.
- Found: `/status` and the log's BOOT_BANNER still say version "unknown" on a source run (DEF-142,
  cosmetic: `app.utils.version` does not read `version_stamp.txt`).

**Still to do in the pilot:**
1. Dhivakar sets the VPS strategy modes and lots to match his Mac (PAPER), with Telegram off on the VPS
   so he gets no double alerts.
2. For about a week: compare VPS PAPER entries/exits with his Mac LIVE trades; watch reconnects, CPU,
   RAM and `/health`.
3. Go/no-go written here. If go: cut-over on a weekend (section 11), using his main Kite app with the
   VPS IP whitelisted. **Never copy his Mac's data or `relay_config.json` to the VPS before that
   weekend:** LIVE modes plus a whitelisted relay would mean two engines trading one account.

**15 Dec 2026:** v12.0.72 installed via `scalp-update`. Ionic switched to LIVE from the Fleet Monitor Support page
(confirm box ticked); its first LIVE entry at 09:18 was refused by Zerodha because the VPS reached Kite over its IPv6
while only the IPv4 is whitelisted (DEF-174). Fixed by preferring IPv4 in `/etc/gai.conf` (section 4) and restarting
the app; verified Kite is reached from the whitelisted IPv4 as the app user.

---

## 3. Hostinger VPS plans (read 29 Nov 2026, Black Friday prices)

Source: https://www.hostinger.com/pricing/vps-hosting (24-month term, the only one shown; paid upfront).

| Plan | vCPU | RAM | NVMe | Bandwidth | Intro | Renewal |
|---|---|---|---|---|---|---|
| KVM 1 | 1 | 4 GB | 50 GB | 4 TB | $6.49/mo ($155.76) | $11.99/mo |
| KVM 2 | 2 | 8 GB | 100 GB | 8 TB | $8.79/mo ($210.96) | $14.99/mo |
| KVM 4 | 4 | 16 GB | 200 GB | 16 TB | $12.99/mo ($311.76) | $28.99/mo |
| KVM 8 | 8 | 32 GB | 400 GB | 32 TB | $25.99/mo ($623.76) | $49.99/mo |

- Every KVM plan: **dedicated IPv4**, full **root** access, free **weekly backups**. Plans can be upgraded later.
- Linux only (no Windows offered). Distros are not listed on the page; Ubuntu is the usual choice.
- The page says only "data centers worldwide". **Check at checkout that an India location is offered**; otherwise tick latency and feed stability will be worse than at home.
- Prices are promotional and will change.

### Which plan

- **RAM is not the limit.** Measured idle: ~240 MB (no licence, no feed, no strategies). Live use will be more, but should fit in 4 GB. Not yet measured live.
- **CPU is the limit.** Feed, every strategy loop, schedulers and the OS share the cores. On 1 vCPU a backtest or a big pandas job would slow the live loop.
- **Disk:** Anbu's `~/.scalp-app` is 21 GB, of which 19 GB is `backtest/`. Live use needs about 2 GB.
- **Recommendation: KVM 2** ($8.79 → $14.99). KVM 1 is possible for live-only use with no backtests on the server.

---

## 4. Static IP and the relay droplet

- SEBI requires Kite API orders to come from a registered static IP (`INSTALLATION.md`, "Setting Up Your Static IP").
- Today: the app sends order calls to the user's relay droplet (Connections → "Static IP — Order Relay", port 8001), whose IP is whitelisted at developers.kite.trade.
- On a VPS the server's own IP is the static IP. **No relay is needed:** with no relay configured the executor calls Kite directly. The "no direct calls when relays are set" rule is in `backend/app/execution/zerodha_executor.py` (RELAY_REJECT_PASSTHRU_20260915; escape hatch `relay_config.json` → `"allow_direct_fallback": true`).
- **One VPS per person.** The guide already says not to share a server or IP.
- **Never set a Tailscale exit node on the VPS**: Kite traffic must leave from the whitelisted public IP.
- **Users who stay on their Mac/PC still need the relay droplet.**
- **Anbu's own droplet stays**: it runs the licence server and Fleet Monitor for the whole fleet.
- **Prefer IPv4 on the VPS** (KITE_IPV4_20261215, DEF-174, 15 Dec 2026). Kite's whitelist holds the VPS's IPv4, but a
  Hostinger box also has a public IPv6 and reaches `api.kite.trade` over IPv6 first; Zerodha then refuses the order
  ("IP … is not allowed to place orders for this app"). Ionic's first LIVE entry on Dhivakar's VPS failed this way
  and was unwound, no leg filled. Fix: `precedence ::ffff:0:0/96  100` in `/etc/gai.conf`, then restart the app. The
  installer writes it now (idempotent, backup kept); Dhivakar's VPS got it by hand the same day. Kite's profile page
  takes up to two whitelisted IPs, so the IPv6 can be added there as a second line too.
- The optional secondary relay loses its point: if the VPS is down, the whole app is down.

---

## 5. The Linux test (29 Nov 2026)

**Setup:** Colima (Apple Virtualization + Rosetta) on Anbu's Mac; image `linux/amd64`, Ubuntu 24.04 with Python 3.10 (deadsnakes PPA), the same as a Hostinger KVM. Source from `git archive HEAD backend frontend`: no data, no credentials. Recipe: `docs/vps/Dockerfile`. Colima and the image were removed afterwards.

**Safety during the test:**
- `SCALP_LICENSE_SERVER=http://127.0.0.1:9` and `SCALP_MONITOR_URL=http://127.0.0.1:9` so the container never reached the real licence server or Fleet Monitor (it would have shown up as a new machine).
- Port mapped to the host only while Scalp was not running (checked with `lsof`). **Never run it while the app is up**: it takes port 47321.

**Results:**

| Check | Result |
|---|---|
| Frontend build (`npm ci`, `react-scripts build`) | OK |
| `pip install -r backend/requirements.txt` on Python 3.10 | OK, no changes |
| Boot | Up in ~15 s; no ERROR/CRITICAL in `backend.log` or the audit log |
| FD limit block | soft 1024 → 8192 |
| `/health` | `{"status":"ok","db":"ok"}` |
| Audit log | "No credentials found", "Status=UNACTIVATED", every strategy "not licensed — skipping", version check ConnectError (expected: blocked) |
| UI at `http://127.0.0.1:47321/` | Loads: status bar Connected / Engine idle / No Broker / Weekend / IST clock; stops at "Activate Scalp Terminal" (expected) |
| Memory | ~240 MB idle |

**Not covered:** licence activation, Kite login, ticks, orders without a relay, a full trading day's CPU/RAM, India latency.

**To rerun** (needs a container runtime, e.g. `brew install colima docker && colima start --vm-type vz --vz-rosetta`):

```bash
mkdir -p /tmp/vps-ctx/src && git archive HEAD backend frontend | tar -x -C /tmp/vps-ctx/src
docker build -t scalp-vps-test -f docs/vps/Dockerfile /tmp/vps-ctx
docker run -d --name scalp-vps -p 127.0.0.1:47321:47321 scalp-vps-test   # only while Scalp is NOT running
curl -s http://127.0.0.1:47321/health
docker rm -f scalp-vps
```

---

## 6. What the code does today that matters on a VPS

| Area | Today | On a VPS | File |
|---|---|---|---|
| Backend address | `SCALP_HOST` (default `127.0.0.1`), `SCALP_PORT` (47321) | Set `SCALP_HOST` to the Tailscale `100.x` IP (or `0.0.0.0` behind a firewall) | `backend/main.py` |
| UI files | Served by the backend from `frontend/build` | Works as is | `backend/app/api_server.py` (SCALP_UI_SERVE) |
| UI → API address | Desktop: injected `127.0.0.1:47321`. Browser: `http://<page hostname>:47321` | Browser over Tailscale works with no change. An HTTPS proxy on 443 does **not** (port and http are fixed) | `frontend/src/api.js`, `frontend/src/api/base.js` |
| Desktop shell | Always starts a local backend and injects `127.0.0.1` | Needs a "Remote mode" (phase 4) | `desktop/src-tauri/src/main.rs`, `runtime.rs` |
| Licence | Tied to one machine (macOS IOPlatformUUID, Windows MachineGuid, Linux `/etc/machine-id`); a copied licence shows "bound to another machine" | The licence moves to the VPS; the Mac copy becomes invalid | `backend/app/license/machine_id.py`, `license_client.py` |
| Fleet membership | Anbu adds every machine (DEF-121) | Add the VPS as a new machine | Fleet Monitor |
| Kite login | Redirect to `/zerodha/callback`, published by **Tailscale Funnel**, which the **desktop shell** sets up at each launch (TS_FUNNEL_SCOPE_20261017). Backend `funnel_guard.py` lets only that path through Funnel | The installer must set up Funnel itself (`tailscale funnel` for `/zerodha/callback` only), and the user's Kite redirect URL must change to the VPS's `*.ts.net` name | `desktop/src-tauri/src/runtime.rs`, `backend/app/utils/funnel_guard.py`, `backend/app/api/zerodha_routes.py` |
| Updates | Desktop: Tauri updater (download, verify, install, relaunch). Browser: advisory banner only | Built (phase 3, section 10a): the banner shows **Update & Restart**; `scalp-update` on the server | `frontend/src/components/UpdateBanner.jsx` |
| Restart App | Desktop: Tauri relaunch. Browser: `POST /api/system/restart` starts a relauncher (`Popen`, new session), then `os._exit(0)` | Under systemd, the relauncher is in the service's cgroup and is killed when the main process exits, and `Restart=always` would start a second copy. Built (phase 2): under `SCALP_SUPERVISED=systemd` it only exits and systemd starts it again | `backend/app/api/system_restart_routes.py`, `frontend/src/components/RestartAppButton.jsx` |
| Crash restart | Desktop shell watchdog (WATCHDOG_RESTART_20261126) | systemd `Restart=on-failure` | `desktop/src-tauri/src/runtime.rs` |
| Open files limit | Raised at boot to min(hard, 8192) | Works (tested) | `backend/main.py` (FD_SOFT_LIMIT) |
| Old Dockerfile | Port 8000, `python:3.10-slim`, uvicorn on `0.0.0.0` | Out of date; do not use. Use `docs/vps/Dockerfile` as the reference | `backend/Dockerfile` |

---

## 7. Networking and security

- **Tailscale on the VPS** (official Linux install). Works on Hostinger KVM.
- Bind the app to the Tailscale IP, or `0.0.0.0` with `ufw` denying 47321 on the public interface. **Never open 47321 to the internet**: the API has no login of its own.
- **Funnel publishes only `/zerodha/callback`** (as on the Mac today).
- **SSH**: key-only, no password login; optionally SSH only over Tailscale.
- **No exit node** on the VPS (section 4).
- Alternative without Tailscale: SSH tunnel `ssh -L 47321:localhost:47321 user@vps`. Works, but phone access is harder and Kite's redirect still needs a public HTTPS callback.

---

## 8. How the user sees the app

**Today, no code change:** install Tailscale on the Mac/PC/phone, open `http://<vps-tailscale-ip>:47321`. Make it app-like with Chrome/Edge "Install page as app" or Safari File → "Add to Dock" (own window, own Dock/taskbar icon). The screens are the same as the desktop app.

Differences from the desktop app: the update banner only says an update exists; Restart App uses the browser path; Kite login opens a tab and returns to the VPS; Telegram alerts unchanged.

**Later (phase 4): desktop "Remote mode".** The installed app asks once for the VPS address, starts no local backend and connects to the VPS. To the user it looks exactly like today.

---

## 9. What changes for a user moving from a Mac

**Easier:**
- The Mac can sleep, travel, restart or update during market hours; trading carries on.
- Home problems stop mattering: Wi-Fi drops, a router IP clash (see `docs/INCIDENT_2026-11-20_FEED_STALLS_IP_CLASH.md`), antivirus dropping the feed, power cuts, surprise OS restarts.
- One server instead of Mac + relay droplet: one less way for orders to fail.
- Phone access the same as today.

**Harder or different:**
- Updates are one click in the browser banner (section 10a), but take 1–3 minutes with the app down.
- A browser window instead of the app until phase 4.
- Kite redirect URL changes once.
- Someone must look after a Linux server. The installer sets up auto-start, security updates and the firewall; backups wait for phase 6.
- Moving over takes one careful session (section 11).
- Costs more than a small droplet (KVM 2 ≈ $9–15/month).

**Verdict:** easier day to day, but only worth offering to non-technical users once phases 1–4 exist.
Without them a user swaps "keep my Mac awake" for "look after a Linux server".

---

## 10. The plan

Each code phase ships as its own `apply_<name>.py` (fence, `.bak-<FENCE>`, `--rollback`), with tests and QA Register rows.

### Phase 0: Manual pilot (no code)
- One KVM 2 in India (if offered), Ubuntu 24.04, set up by hand following `docs/vps/Dockerfile` steps directly on the host (venv in `/home/scalp/venv`, app in `/home/scalp/app`) or in Docker.
- A plain systemd unit (`Restart=on-failure`, `User=scalp`, `LimitNOFILE=8192`, `Environment=SCALP_HOST=<tailscale ip>`).
- Tailscale + Funnel for `/zerodha/callback` by hand; new Kite app redirect URL; whitelist the VPS IP.
- Anbu adds the VPS to the fleet; activate a licence (a spare/test key, not a user's live key).
- One week PAPER, then LIVE with 1 lot.
- **Measure:** RAM/CPU through a full day, tick latency vs Anbu's Mac, reconnects, `/health` uptime, order round-trip without a relay.
- **Exit:** a written go/no-go in this file.

### Phase 1: Installer — built (10a)
- One command (`curl … | bash` or a downloaded script): creates user `scalp`, installs Python 3.10 + venv, unpacks a release (backend + built frontend), writes the systemd unit, installs Tailscale and sets up Funnel for the callback only, `ufw` (allow SSH, deny 47321 publicly), `unattended-upgrades`, timezone Asia/Kolkata, time sync.
- Idempotent; a re-run repairs. `--uninstall`.
- Release artifact: a Linux tarball added to the release pipeline (`deploy-scalp.command`), next to arm/intel/win.

### Phase 2: Restart under systemd — built (10a)
- Detect systemd (`INVOCATION_ID` env or an explicit `SCALP_SUPERVISED=systemd`).
- In that mode `/api/system/restart` starts no relauncher; it exits and systemd starts a fresh copy (`Restart=always` or a non-zero exit code with `Restart=on-failure`).
- Test: the restart handler picks the right path in each mode; boot-id changes after restart.

### Phase 3: Updates on a VPS — built (10a)
- An "Install update" button in the browser update banner when the backend says it is supervised.
- Backend downloads the Linux release, checks its signature/sha, unpacks beside the current one, switches a `current` symlink, exits; systemd starts the new version. Keeps the previous version for rollback.
- Keeps the market-hours warning (installing during market hours is the user's call, as today).
- Test: bad signature refused; failed boot rolls back to the previous version.

### 10a-2. Updates from the Fleet portal (REMOTE_UPDATE_20261216, TD-255)

From the release after v12.0.78 a VPS is updated by an admin, not by its user:

- **Fleet page**: every machine shows its version; one below **Min App Ver** (License Admin) has an
  amber *Update available · v…* tag that opens its Support → Actions.
- **Support → Actions → Update the app**: *Update to v… and restart* (only when behind) and *Roll back
  to the previous version*. The app checks again: VPS only, the version is Min App Ver, and it refuses
  in market hours (Mon–Fri 09:00–15:50 IST) or with a LIVE leg open unless the box is ticked. It answers
  first, then writes `update-request.json` (`{"action": "rollback"}` for a roll-back) for
  `scalp-updater`, which installs, restarts, checks health and goes back by itself on a failure.
- **Telegram**: `/update vps`, `/rollback vps`, `/restart vps` (add `force` to override the guards).
- **Going back to a version before Ember's Edition F** (EMBER_F_20270101): set Ember to OFF first, with no Ember trade open. The older
  version reads the same settings file and would trade its old rules in the mode that stands there, LIVE included.
- The app's **Update banner is gone on a VPS** (`/system/version` says `managed_remotely`). The desktop
  app is unchanged.
- Health (Support → Health) shows `vps_update`: the last update's state and the version it can go back to.

### 10a. What phases 1–3 built (VPS_UPDATER_20261208, TD-171)

- **Release package.** CI job `build-linux` (marker `[linux]`; `deploy-scalp.command` asks
  "Also build the Linux (VPS) package?") packs `Scalp-v<v>-linux-x86_64.tar.gz` (backend from git,
  built UI, `vps/`), boots it once on Python 3.10, signs it with the **same key as the desktop
  updater** and publishes it to `scalp-releases` with `latest-linux-x86_64.json`,
  `install-scalp-vps.sh` and `scalp_vps_update.py`. Built by `vps/build_linux_release.sh`.
- **Installer** `vps/install-scalp-vps.sh` (as root; re-run repairs):
  `curl -fsSL https://github.com/anbu101/scalp-releases/releases/latest/download/install-scalp-vps.sh | sudo bash`.
  Python 3.10, user `scalp`, Asia/Kolkata, unattended security updates with **no auto-reboot**,
  `ufw` (SSH open, 47321 on `tailscale0` only), key-only SSH when a key is present, Tailscale
  (refuses an exit node) + Funnel for `/zerodha/callback` only, the systemd units, `scalp-update`.
  It moves a hand-made `/home/scalp/app` + `venv` aside as `*.legacy-YYYYMMDD` (data in
  `~/.scalp-app` is kept). Options: `--version`, `--no-harden`, `--no-tailscale`, `--uninstall`.
- **Layout.** `/home/scalp/releases/<v>/` (each with `venv` → a shared `venvs/<hash>`, rebuilt only
  when requirements change), `/home/scalp/current` → the running one. `scalp.service` runs
  `current/venv/bin/python backend/main.py` with `SCALP_SUPERVISED=systemd`, `Restart=always`.
- **Updater** `vps/scalp_vps_update.py` (`scalp-update check|status|install|rollback`): downloads,
  checks the signature (refuses anything unsigned, tampered or from outside `scalp-releases`),
  unpacks safely beside the running version, builds or reuses the venv, switches `current`,
  restarts, waits for `/health` and the new version (4 min), and **switches back** if it does not
  come up. Keeps the current and previous versions. AUDIT_FIXES_20261224 (DEF-250): it also reads
  `/boot-status` and switches back when a part (a strategy, the scheduler) did not start that did
  start under the old version. Not counted: a part that already failed before the update, and errors
  of the broker, the network, the disk or a busy database (all are in `update.log`). The updater
  that runs is the one of the version being replaced, so a change here works from the update after.
- **From the UI.** The banner calls `GET /api/vps/update`; **Update & Restart** (two taps, the
  market-hours warning) posts `/api/vps/update/install`, which only writes
  `~/.scalp-app/vps/update-request.json`. systemd's `scalp-updater.path` starts the updater as
  user `scalp`; the page shows the steps and reloads on the new version. Log:
  `~/.scalp-app/vps/update.log`.
- **DEF-139.** Run from source, the app read no version (`/system/version` gave null), so a VPS
  could not tell it was out of date. It now reads `backend/app/version_stamp.txt`.
- Tests: `vps/test_vps_update.py` (TC-VPS-0001…0015), `backend/app/api/test_vps_update_routes.py`
  (TC-VPS-0101…0110).
- **Which version (TD-173, TD-174).** The banner, `scalp-update install` and the installer, when not
  given `--version`, install the **Min App Ver** release (licence server: `/update/linux/x86_64/<v>`
  for the banner, `/min_version` for the other two; HTTPS, then the plain port). At or above Min App
  Ver they do nothing, and they never go back to an older version. Licence server unreachable or Min
  App Ver not set: they stop with a message (pass `--version V`). `scalp-update check` shows the
  running version, Min App Ver and the newest published one. A re-run of the installer keeps a
  version already at or above Min App Ver. Tests `vps/test_vps_pin_backup.py` (TC-VPS-0020…0026).

### 10b. Nightly backups (phase 6, VPS_PIN_BACKUP_20261208, TD-174)

- `scalp-backup.timer` runs `vps/scalp_vps_backup.py run` as `scalp` every day at **16:30 IST**
  (after the close; a missed run catches up at boot), at low CPU/disk priority.
- It copies `~/.scalp-app` **without `backtest/`** (recordings, hundreds of MB, not needed to trade)
  into `/home/scalp/backups/scalp-data-<date-time>.tar.gz` (folder 700, files 600). SQLite
  databases are copied with SQLite's online backup, so a copy taken while the app runs is
  consistent, and each copy passes `PRAGMA quick_check`. The newest **14** are kept. On the pilot:
  about 3.7 MB per night.
- `sudo scalp-backup run | list | status`; last result in `~/.scalp-app/vps/backup-status.json`,
  history in `~/.scalp-app/vps/backup.log`. A run that cannot finish (disk nearly full, data
  missing) writes no archive and records `failed`.
- **Restore** (app stopped; outside market hours):
  ```bash
  sudo systemctl stop scalp
  sudo -u scalp mv /home/scalp/.scalp-app /home/scalp/.scalp-app.before-restore
  sudo -u scalp tar -xzf /home/scalp/backups/scalp-data-<date-time>.tar.gz -C /home/scalp
  sudo -u scalp mv /home/scalp/.scalp-app.before-restore/backtest /home/scalp/.scalp-app/
  sudo systemctl start scalp
  ```
- An existing VPS gets the timer when the installer is run again (`sudo bash install-scalp-vps.sh`,
  keeps its version); an update through the banner alone does not add systemd units.
- Releases before the one that brought this (after 12.0.54) carry no `scalp_vps_backup.py`; the
  installer says so, and backups start once the VPS runs a later release.
- Hostinger's weekly snapshot of the whole server stays as the second layer.
- Tests `vps/test_vps_pin_backup.py` (TC-VPS-0027…0031).

### 10c. Off-server copy on the licence droplet (VPS_OFFSITE_BACKUP_20261208, TD-175)

<!-- ── VPS_OFFSITE_BACKUP_20261208 ── -->
- After each nightly backup the VPS uploads a **slim copy** to the licence droplet
  (`POST https://139-59-8-202.sslip.io:8443/backup/upload`, its licence key + the machine the licence
  is bound to). HTTPS only: the plain port answers 404. Caddy allows 1 GB on that path only.
- **Slim = an allow-list** (`OFFSITE_DIRS` / `OFFSITE_FILES` in `vps/scalp_vps_backup.py`): `data/`
  (trades database), `state/` (without `instruments_history/`), `strategies/`, `config/`, `recon/`,
  `slippage/`, `license/`, `trade_intents/`, `exports/`, `app_settings.json`, `global_config.json`,
  `strategy_config.json`, `VERSION`, top-level `*.db`. **Never broker credentials** (`zerodha/`,
  `angelone/`, `relay_config.json`, `telegram_config.json`); the droplet also refuses an archive
  that has them. **Login files inside an allowed folder** (`state/dhan_creds.json`,
  `state/fleet_view_session.json`, `config/tvx_v1.json`, any copied Kite, relay or Telegram file, at any depth) are
  left out too since BACKUPS_20261224 (DEF-255); the list is `backend/app/utils/secret_files.py`, and both sides carry
  the same copy. When a VPS on an older version still sends one, the droplet takes the file out, keeps the rest of the
  backup and sends the admin one Telegram message naming the files. No logs, captures or `.bak` copies. After a restore from the droplet the user
  enters their Kite API key and secret again and logs in.
- **Size:** the pilot 2.5 MB; a desktop with 7 weeks of history about 140 MB; plan on up to
  250 MB per copy within a year.
- **The droplet keeps two per licence:** `latest` (each upload replaces it) and `weekly` (the latest
  when the weekly one is 7 days old, so 7–14 days old; a hard link, no extra space until the next
  upload). In `/opt/scalp-license/data/vps_backups/<id>/`. 10 users ≈ 5 GB of the droplet's 19 GB
  free. An upload that would leave less than 3 GB free is refused (507); the VPS keeps its own 14
  nights either way.
- **Alert:** a licence that has uploaded before and has not for 36 h gets one admin Telegram alert,
  and a "resumed" note on its next upload.
- **On the VPS:** the upload is tried 3 times (1 and 2 minutes apart); a refusal is not retried; a
  failure never touches the local backup and is recorded under `offsite` in `backup-status.json`.
  `sudo scalp-backup upload` sends it again. `SCALP_BACKUP_OFFSITE=0` turns it off.
- **Admin** (on the droplet):
  ```bash
  S=$(cat /opt/scalp-license/secrets/admin_secret.txt)
  curl -s -H "X-Admin-Secret: $S" https://139-59-8-202.sslip.io:8443/admin/vps_backups
  curl -s -H "X-Admin-Secret: $S" -o latest.tar.gz https://139-59-8-202.sslip.io:8443/admin/vps_backups/<id>/latest
  ```
  The list shows each licence's label, last upload, sizes and whether it is overdue (no keys).
- **Restore from the droplet** (VPS lost): new VPS through the installer, copy the archive to it,
  then the restore steps in 10b; move the licence to the new machine (admin rebind); the user enters
  the Kite API key and secret and logs in.
- **Deploy order:** licence server (`deploy-license-server.command`) and the Caddyfile
  (`monitor_server/deploy-monitor.command`) before a VPS runs a release that uploads; until then
  the upload fails (recorded) and the local backups carry on.
- Tests `license_server/test_vps_backups.py` (TC-VBK-0001…0010, TC-BKUP-0003…0006), `vps/test_vps_offsite_backup.py`
  (TC-VPS-0036…0041, TC-BKUP-0001…0002), `backend/app/utils/test_secret_files.py` (TC-BKUP-0010…0014).

### 10e. Read-only mirror for backtest trust (TRUST_MIRROR_20261217, TD-276)

<!-- ── TRUST_MIRROR_20261217 ── -->
- An **admin** licence, from the machine it is bound to, may read a **filtered** copy of a VPS's latest
  backup: `GET /mirror/list`, `GET /mirror/latest?id=<id>` (HTTPS only; its licence key + machine).
  The admin Mac uses it to compute live-vs-backtest slippage and the gap (`backend/app/trust/trust_mirror.py`,
  copy under `~/.scalp-app/trust/mirror/<id>/tree/`).
- **Consent per backup, off by default.** After the VPS's owner agrees, switch it on (on the droplet):
  ```bash
  S=$(cat /opt/scalp-license/secrets/admin_secret.txt)
  curl -s -H "X-Admin-Secret: $S" https://139-59-8-202.sslip.io:8443/admin/vps_backups          # find the <id>
  curl -s -H "X-Admin-Secret: $S" -H "Content-Type: application/json" -d '{"allow": true}' \
       https://139-59-8-202.sslip.io:8443/admin/vps_backups/<id>/mirror
  ```
  `{"allow": false}` switches it off again and removes the built copy.
- **What it carries:** `data/`, `slippage/`, `exports/`, `recon/`, `trade_intents/`, `VERSION`. Never
  `license/`, `config/`, `strategies/`, `state/` or a settings file. The stored backup is not changed.
- **Limits and audit:** 6 file pulls a day per calling licence (429 after); every list and pull, allowed or
  refused, is a line in the audit log: `curl -s -H "X-Admin-Secret: $S" …/admin/mirror_audit`.
- Tests `license_server/test_vps_mirror.py` (TC-TRUST-0053…0060), `backend/app/trust/test_trust_mirror.py`
  (TC-TRUST-0061…0066).

### 10d. Day logs on the licence droplet (VPS_LOG_UPLOAD_20261215, TD-234)

<!-- ── VPS_LOG_UPLOAD_20261215 ── -->
- Decided by Anbu on 15 Dec 2026: every VPS sends its **day logs** (`~/.scalp-app/logs/YYYY-MM-DD.log`,
  PAPER activity included) to the licence droplet each night; the welcome sheet tells the user. They feed
  the log-watching agent (TD-235). Desktop installs send nothing.
- **When:** at the end of each nightly backup run (16:30 IST), after the off-server copy. The day logs of
  the last 3 days whose size changed since they were last sent: the 16:30 run sends today so far, the next
  run the rest of it. Not `backend.log`, not the sub-folders (`cas_observe/`, `vet_spreads/`).
- **Secrets stay on the VPS:** before sending, token-shaped values are replaced by `<hidden>` (Telegram bot
  token, Kite access / request token, API key and secret, `Authorization` header, passwords, TOTP) and the
  licence key by `<licence>`. Instrument tokens and trading lines are kept.
- **Size:** a busy market day is ~11 MB of log, ~0.7 MB gzipped; 10 users × 14 days ≈ 100 MB.
- **Upload:** `POST https://139-59-8-202.sslip.io:8443/logs/upload`, gzip body, headers `X-Scalp-Key`,
  `X-Scalp-Machine` (the machine the licence is bound to), `X-Scalp-Day`. HTTPS only (the plain port
  answers 404); Caddy allows 32 MB on that path. A day that is older than 14 days, in the future, not
  gzip, not text, or unpacks past 400 MB is refused.
- **The droplet keeps 14 days per licence** in `/opt/scalp-license/data/vps_logs/<id>/<day>.log.gz` (the
  same `<id>` as the backups); each upload removes older days on every machine.
- **On the VPS:** recorded under `logs` in `backup-status.json` (sent days, failures, how many values were
  hidden); a failure never touches the backup and the day is sent at the next run. `sudo scalp-backup logs`
  sends now. `SCALP_LOG_UPLOAD=0` (or `SCALP_BACKUP_OFFSITE=0`) turns it off.
- **Admin** (on the droplet):
  ```bash
  S=$(cat /opt/scalp-license/secrets/admin_secret.txt)
  curl -s -H "X-Admin-Secret: $S" https://139-59-8-202.sslip.io:8443/admin/vps_logs
  curl -s -H "X-Admin-Secret: $S" https://139-59-8-202.sslip.io:8443/admin/vps_logs/<id>/<YYYY-MM-DD> | gunzip | less
  ```
- **Deploy order:** licence server and the Caddyfile before a VPS runs a release that sends; until then
  the upload fails (recorded) and the backups carry on.
- Tests `license_server/test_vps_logs.py` (TC-VLOG-0001…0011).

### Phase 4: Desktop "Remote mode" + one-engine guard
- Settings in the desktop app: "Run on this computer" (today) or "Connect to my server" (VPS address).
- Remote: the shell starts no backend, does not kill port 47321, injects the VPS address, skips Funnel setup.
- **One-engine guard:** two backends must never trade the same Kite account. The licence being tied to one machine may already stop the old Mac copy from trading; **confirm in phase 0**. If not, add an explicit guard (e.g. the licence server allows one live engine per account).
- Test: remote mode never spawns a backend; the guard refuses a second engine.
- **One-engine guard — built 8 Dec 2026** (ENGINE_LEASE_20261208, TD-172):
  - While any Zerodha strategy is LIVE or PAPER_LIVE, the app claims its account on the licence
    server every 60 s (`POST /engine_lease`, on the liveness ping's beat). The account is sent as a
    hash of broker + client id; the client id never leaves the machine.
  - The holder is a licence key plus its bound machine. A second machine is refused until the
    holder releases it (no strategy LIVE any more) or has been silent for 3 minutes (app closed).
  - Refused: new short entries are refused through the instance guard's gate (exits never), with
    a critical page every 10 minutes. A PAPER-only engine (the pilot VPS) claims nothing.
  - **Fail-open** (Anbu's call): no answer, an old server or a licence problem means carry on.
    A refusal fades 5 minutes after the server last said so. INSTANCE_GUARD_20261115 (order tags)
    still catches a second engine after its first order if the server was down.
  - Handing over (Mac → VPS): set the Mac's strategies off LIVE (frees it at once) or quit the
    app (frees it after 3 minutes), then set the VPS LIVE.
  - Server: `license_server/engine_lease.py` (`engine_leases.json`), `GET /admin/engine_leases`.
    App: `backend/app/execution/engine_lease.py`. Tests TC-LEASE-0001…0012 (app),
    TC-LEASE-0101…0110 (server). Deploy with `license_server/deploy-license-server.command`.

### Phase 5: Migration tool + guide
- Export on the Mac: `~/.scalp-app` without `backtest/` (≈2 GB), only when flat and outside market hours.
- Import on the VPS; move the licence; Anbu adds the VPS to the fleet (DEF-121).
- Checklist in section 11; user guide in INSTALLATION.md.

### Phase 6: Backups and monitoring — backups built (10b), off-server copy and its alert (10c); VPS-silent alert not yet
- Nightly copy of the database and `state/` on the VPS (kept 7–14 days), on top of Hostinger's weekly backups.
- Fleet Monitor shows VPS machines like any other; alert if the VPS stops reporting.

---

### 10f. Sphinx's option days for machines that lack them (SNX_HANDOUT_20261230, TD-427)
- A new machine cannot work out Sphinx's earlier days: the broker has no candles of expired contracts. The Mac with
  `"sender": true` in its trust settings hands its last 60 days over after the evening's parity (17:10 and the retries) and
  once more at 08:00: `POST /sphinx/days`, one part an index (about 0.7 MB; Caddy takes 1 MB), admin licence only.
- Every machine that runs Sphinx (PAPER or LIVE) asks at 08:00, or when the app starts later, for the days it lacks:
  `GET /sphinx/days`, `GET /sphinx/lines`. Its licence must allow SNX_V1. Without an answer, or with fewer than 20 days, it
  asks again every ten minutes until 09:30. A day it has is never replaced; without the server the day goes on as before.
- Kept on the droplet in `DATA_DIR/sphinx_days/` (`license_server/sphinx_days.py`), per number of the reading rules
  (`sphinx_lines.RULES`), so another app version gets nothing instead of other numbers.
- Log lines: `[SNX][HISTORY] … from the licence server {…}` on the machine, `[SNX][HANDOUT]` on the Mac.

### 10g. Ember's option days for machines that lack them (EMBER_F_20270101, TD-438)
- The same way as Sphinx's days (10f), through doors of their own: `POST /ember/days` from the sending Mac (17:10 and the retries,
  and once more in the morning), `GET /ember/days` and `GET /ember/lines` from every machine that runs Ember. Its licence must
  allow EMC_V1. NIFTY and Sensex come in two parts of 30 days each, because 60 days are over the 1 MB Caddy takes.
- Kept on the droplet in `DATA_DIR/ember_days/` (`license_server/sphinx_days.py`), per number of the reading rules
  (`ember_lines.RULES`), apart from Sphinx's.
- Needs the licence server of January 2027. An older one answers 404: a machine then goes on with the days it has, and the
  Mac's log says that the server does not know Ember's days yet.
- Log line on the Mac: `[EMC][HANDOUT]`.

## 11. Migration checklist (per user)

1. Non-trading day, all strategies flat, app closed on the Mac.
2. VPS ready (phase 1 installer, or phase 0 by hand). Tailscale signed in to the user's tailnet.
3. Whitelist the VPS IP at developers.kite.trade (IP whitelist). The installer makes the VPS prefer IPv4 (section 4);
   check with `curl -s -o /dev/null -w '%{local_ip}\n' https://api.kite.trade/` that it shows the whitelisted IPv4.
4. Change the Kite app's redirect URL to `https://<vps-name>.<tailnet>.ts.net/zerodha/callback`.
5. Copy `~/.scalp-app` without `backtest/` to the VPS.
6. Move the licence to the VPS; Anbu adds the VPS to the fleet.
7. Start the app; check `/health`, the UI over Tailscale, Kite login, ticks.
8. Remove the relay in Connections (or leave none configured).
9. PAPER for a day, then LIVE.
10. Shut down the user's relay droplet once LIVE has run cleanly for a few days.
11. Tell the user: do not open the old Mac app in "Run on this computer" mode.

### 11a. Onboarding a new user (design, not built yet; TD-176)

<!-- ── VPS_ONBOARDING_DESIGN_20261208 ── -->

Written 8 Dec 2026, to be built **after Dhivakar's cut-over**. Sections 11 and 2a are the
migration of an existing user. This section is for the next people: most will be **new users**
(no old Mac app, no data), **not technical**, and may have **no laptop**, only a phone.

#### Today: about 12 manual steps

Buy a VPS, SSH in, run the installer, sign the server in to Tailscale (the installer stops at
`tailscale up` and waits for someone to open a link), create a licence, enter the key in the app,
add the machine to Fleet Monitor, give the user Tailscale access, create a Kite app, set its
redirect URL and IP whitelist, enter the API key and secret, log in to Kite, set up Telegram,
turn on strategies. Anbu does most of it; the user has to do the Kite parts from their own Kite
account.

#### The design: Anbu runs one command, the user follows one screen

**1. `./onboard-vps.command <name> <vps-ip> <user-email>` (Anbu's Mac, repo root)**

1. Creates the licence (admin API) with the name as its label.
2. Makes a one-use Tailscale pre-auth key (Tailscale API) for the hostname `scalp-<name>`.
3. SSHes in as root with Anbu's key and runs the installer unattended:
   `install-scalp-vps.sh --ts-authkey <key> --hostname scalp-<name> --license-key <key>`.
   The installer has these flags since 15 Dec (VPS_ONBOARD_FLAGS_20261215, TD-230): `--ts-authkey`
   (runs `tailscale up --authkey`, no link to open), `--hostname` (`tailscale set --hostname` on a
   server already signed in), and `--license-key` (once the app answers, activates through its own
   `/system/license/activate`, then restarts it once so the licensed strategies start; writing
   `license_key.txt` alone would not do, the server refuses heartbeats for a key never activated).
   A run with the same key again changes nothing. Tests TC-VPS-0023…0032.
4. Adds the machine to Fleet Monitor.
5. Shares the Tailscale node with the user's email (Tailscale "share node").
6. Checks: `/health` answers, the backup timer is on, the first off-server backup reached the
   droplet (`scalp-backup run`), the version label shows.
7. Writes a **welcome page** for the user (one page, printable, also sent on Telegram/WhatsApp):
   the app address, the Tailscale app to install, the Kite redirect URL
   `https://scalp-<name>.<tailnet>.ts.net/zerodha/callback`, and the VPS IP to whitelist.

Run it twice and it does nothing new (each step checks first), so a half-finished run can be
resumed.

**2. A first-run setup screen in the app**

The app opens on it until each step is done; each step has a ✓ and can be skipped and come back to.

1. **Create your Kite app** at developers.kite.trade: the redirect URL and IP are shown with copy
   buttons, so nothing is typed by hand.
2. **Paste the API key and secret** (the same fields as Connections today).
3. **Log in to Kite** (works on a phone).
4. **Telegram** alerts (optional).
5. **Strategies** start in PAPER; LIVE is turned on later, on purpose.

#### Every kind of user

| User | How they use the app | What is different |
|---|---|---|
| Has a laptop, VPS | Browser over Tailscale; the desktop app's Remote mode (phase 4) optional | Nothing; the default case |
| Phone only, VPS | Tailscale app + phone browser | Every page, the setup screen first, must work on a phone screen: a check of the mobile layout is needed before the first such user |
| Laptop, no VPS | The desktop installer, as today | The same licence and welcome page from the command (`--no-vps`), no Tailscale; the setup screen is the same |
| Fresh user (most) | As above | Nothing to copy; the setup screen does everything |
| Existing desktop user moving to a VPS | As above | Section 11, plus a restore of their data instead of a fresh start |

#### Decisions for Anbu before building

- **Who pays for the VPS?** The user (their own Hostinger account; Anbu needs root SSH once),
  or Anbu (one account, cost passed on). It decides whose account the IP and backups sit in.
- **Whose tailnet?** Recommended: **Anbu's**, with the node shared to each user, so Anbu can
  reach every VPS for support and the user needs only a free Tailscale login. To confirm first:
  that Funnel (the Kite callback) works on a shared node, and the free plan's user and device limits.

#### Build order

1. ~~Installer: `--ts-authkey`, `--hostname`, `--license-key` (small).~~ **Done 15 Dec** (TD-230).
2. ~~`onboard-vps.command` with its checks and the welcome page.~~ **Built 15 Dec as "+ New user" on the License
   Admin page** (VPS_ONBOARD_20261215, TD-231): no command on Anbu's Mac; the droplet runs the steps (licence,
   Tailscale key, install over SSH with the TD-230 flags, Fleet Monitor, starting strategies through the support
   door, key expiry off + share invite, checks, welcome sheet). Once per droplet: paste a Tailscale API access token in
   the VPS box (kept in `secrets/tailscale_api_key.txt`, never shown again), and add the droplet's SSH public key (shown
   in the box) at each Hostinger purchase. Code: `license_server/onboard.py`; tests `license_server/test_onboard.py`.
3. ~~The first-run setup screen in the app.~~ **Built 15 Dec** (SETUP_SCREEN_20261215, TD-232): `pages/Setup.jsx`
   behind `components/SetupGate.jsx`, server side `backend/app/api/setup_routes.py`. Five steps (four for standard
   users); the Kite key is checked with Kite's login page before it is saved, the secret at the first login;
   "Paste the address after login" logs in when the callback never arrives. An install that already had Kite keys
   is marked set up, so updating users never see it. Reopen any time from Connections → Setup guide (`#/setup`).
4. A phone check of every page, starting with the setup screen.

---

## 12. Open questions

- ~~Does Hostinger offer an India data centre for VPS, and what is the latency to Kite?~~
  **Yes** (8 Dec): India is offered; Kite ticker connects in about 3.5 ms (section 2a).
- ~~Does the licence binding already stop a second machine from trading the same account?~~
  **No.** Each machine gets its own licence key, and nothing ties a key to a Kite account, so two
  machines with two keys can both trade one account. The phase 4 one-engine guard is needed.
  **Built 8 Dec** (ENGINE_LEASE_20261208, section 10 phase 4).
- ~~Kite's IP whitelist: how many IPs per app~~ **Two** (the profile page: "up to 2 IP addresses, one per line",
  seen 15 Dec 2026). How quickly a change takes effect is still unknown.
- Who looks after each user's VPS (each user, or Anbu for all)? Who pays?
  Needed before onboarding the next user (section 11a, with "whose tailnet").
- Linux release build: PyInstaller binary or source + venv?
- Should Remote mode also work from Windows (yes, if the shell change is shared)?

---

## 13. Risks

| Risk | Mitigation |
|---|---|
| Two engines on one Kite account (Mac and VPS) → double orders | The licence does **not** prevent it (section 12); one-engine guard built (phase 4, ENGINE_LEASE_20261208); migration step 11; during the pilot: VPS PAPER only, separate Kite app with no IP whitelist |
| Port 47321 open to the internet | Bind to Tailscale IP; `ufw`; installer checks |
| VPS down during market hours | systemd restart; Fleet Monitor alert; Hostinger status; kill-switch via phone still needs the VPS |
| A slow update or bad release | Phase 3 rollback to the previous version |
| 1 vCPU starving the live loop | KVM 2 minimum; no backtests on the VPS |
| Exit node or proxy changing the outbound IP | Installer refuses an exit node; documented |
