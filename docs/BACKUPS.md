# Backups

BACKUPS_20261224 (TD-344). Three separate backups exist:

| What | Where it is made | Where it goes |
|---|---|---|
| A desktop (Mac or Windows): this page, sections 1 and 2 | the app itself, once a day | `~/.scalp-app/backups/`, and a second folder if the user picks one |
| A VPS | `scalp-backup.timer`, 16:30 | the VPS, and a slim copy on the licence server (`docs/VPS_MODE.md`, 10b and 10c) |
| The licence server and the Fleet Monitor | `license_server/pull-backup.command`, on the owner's Mac: section 3 | `~/.scalp-app/server_backups/` on that Mac |

## 1. The desktop backup

- **When:** once a day, the first chance after 4 PM. If the app was closed then, at its next start. Never from 9 AM to
  4 PM on a trading day.
- **Where:** `~/.scalp-app/backups/scalp-backup-YYYY-MM-DD.tar.gz` (on Windows `C:\Users\<you>\.scalp-app\backups`). The
  newest 14 are kept. **Connections → Backup** shows the last good one, has "Back up now", and can put a second copy in
  iCloud Drive, Google Drive or any other folder (off until chosen). A backup on the same disk does not survive the
  loss of that disk; the second copy does.
- **In it:** trades, positions, strategy and app settings, slippage and reconciliation records.
- **Not in it:** broker logins, which strategies trade on the second account (Angel One), the licence, the Telegram bot,
  the relay's key, the backtest database, the contract lists by day (`state/instruments_history`), recordings, logs.
  The one list of login files is `backend/app/utils/secret_files.py`.
- **Checked:** each new file is unpacked and compared with the row counts before an old one is removed. A single file
  that cannot be read, or a damaged side database, is left out and named on the card; the trades are backed up anyway.
- **Alert** (bell and Telegram): no good backup for 3 days, less than 3 GB free, a backups folder that cannot be written,
  or a damaged trade database.
- Code: `backend/app/services/data_backup.py`, tests beside it.

## 2. How to restore

Do this outside market hours: every strategy comes back in the mode it had, so one that was LIVE is LIVE again as soon as
the app runs and is logged in to Zerodha.

1. Quit Scalp Terminal (on a Mac also from the menu bar).
2. Restore, one of two ways:

   **With the project folder at hand** (checks the file first, and undoes everything if a step fails):

   ```
   python3 scripts/restore_backup.py                      # lists the backups
   python3 scripts/restore_backup.py ~/.scalp-app/backups/scalp-backup-YYYY-MM-DD.tar.gz
   ```

   **By hand on a Mac** (Terminal; put the date of the backup in the last line, or its path when it is in another folder):

   ```bash by-hand
   mkdir -p ~/.scalp-app && cd ~/.scalp-app
   old=before-restore-$(date +%Y%m%d-%H%M%S)
   mkdir $old
   mv data state strategies config recon slippage trade_intents exports risk $old/ 2>/dev/null
   mkdir -p state
   for f in instance_id instruments_history dhan_creds.json ai_settings.json fleet_view_session.json; do mv $old/state/$f state/ 2>/dev/null; done
   tar -xzf ~/.scalp-app/backups/scalp-backup-YYYY-MM-DD.tar.gz -C ~
   ```

   **By hand on Windows** (PowerShell; the same, with the date of the backup in the last line):

   ```
   mkdir -Force $HOME\.scalp-app | Out-Null; cd $HOME\.scalp-app
   $old = "before-restore-" + (Get-Date -Format yyyyMMdd-HHmmss)
   mkdir $old
   mv data,state,strategies,config,recon,slippage,trade_intents,exports,risk $old -ErrorAction SilentlyContinue
   mkdir state
   foreach ($f in "instance_id","instruments_history","dhan_creds.json","ai_settings.json","fleet_view_session.json") { mv $old\state\$f state -ErrorAction SilentlyContinue }
   tar -xzf $HOME\.scalp-app\backups\scalp-backup-YYYY-MM-DD.tar.gz -C $HOME
   ```

   Move the old `data` folder away as shown; do not unpack over it. A leftover `app.db-wal` beside a restored `app.db`
   damages it. The line before the last one puts back what a backup does not hold.
3. Start Scalp Terminal. On a new computer it asks for the licence key and the Zerodha login, and Telegram and the relay
   are set up again on Connections. **If a strategy traded on Angel One, set up that account and choose it again for that
   strategy in Settings before the market opens.** Until then it trades on Zerodha.
4. **Compare the open positions with Kite before the market opens.** The backup knows the positions of the evening it was
   made; what was opened or closed later is not in it. Where they differ, switch that strategy off in Settings first.
5. The files that were there before are in `~/.scalp-app/before-restore…`. Delete that folder when all is well.

## 3. The licence server and the Fleet Monitor

The server copies its two databases every night, but onto its own disk. `license_server/pull-backup.command` brings a
copy to the owner's Mac.

```
./license_server/pull-backup.command                      # one copy now
./license_server/pull-backup.command --with-key           # the same, plus the secrets, locked with a passphrase
./license_server/pull-backup.command --install-schedule   # every day at 18:15, without the secrets
./license_server/pull-backup.command --uninstall          # stops that; the copies stay
```

- **Copies:** `~/.scalp-app/server_backups/server-YYYY-MM-DD.tar.gz`, one a day, the newest 14, readable by this user only.
  They hold the licence keys and the Fleet Monitor's history, so treat them as private.
- **In it:** the licence database, the Fleet Monitor database, the engine leases, the service files, the Caddy file and
  the server's crontab. **Not in it:** the VPS backups and day logs stored there; each VPS has its own.
- **The secrets** (`--with-key`): the key that signs licences, the admin secret, the bot tokens. **Do this once now, and
  again whenever one of them changes.** Without the signing key a new server cannot issue a licence that the installed
  apps accept. Nobody can open the file without the passphrase; keep it in a password manager, not on the same Mac.
- **Daily run:** a Mac notification appears when no good copy was made for 3 days. The last lines are in
  `~/.scalp-app/server_backups/schedule.log`. After moving the project folder, run `--install-schedule` again.

**To rebuild the server** from a copy:

1. Set up a new server with `license_server/deploy-license-server.command`, then `monitor_server/deploy-monitor.command`.
   Keep the old address if the provider allows it (a reserved IP). The apps, the VPSs and both deploy scripts look for
   the server at its present address, so a new address also needs a release.
2. On the server, stop both services: `systemctl stop scalp-license scalp-monitor`.
3. From the Mac, put the secrets back (it asks for the passphrase):

   ```
   openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -md sha256 -in ~/.scalp-app/server_backups/keys-YYYY-MM-DD.tar.gz.enc \
     | ssh root@SERVER 'tar -C / -xzf -'
   ```
4. Unpack the copy (`tar -xzf server-YYYY-MM-DD.tar.gz`, it makes a folder `server`). From it, copy `license/licenses.db` to `/opt/scalp-license/`, `monitor/monitor.db` to `/opt/scalp-monitor/`,
   and `license/data/*.json` to `/opt/scalp-license/data/`. First remove any `licenses.db-wal`, `licenses.db-shm`,
   `monitor.db-wal` and `monitor.db-shm` there.
5. `systemctl start scalp-license scalp-monitor`, then open the admin page and check the list of licences. A VPS whose read-only
   mirror was on (`docs/VPS_MODE.md`, 10e) needs it switched on again, after its next nightly backup has arrived.
