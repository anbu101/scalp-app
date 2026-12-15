# Debug with Claude (TD-238, DEBUG_LINK_20261215)

Every alert Fleet Monitor relays to Telegram carries a **🛠 Debug with Claude** button. The portal's
Alerts page has the same link next to each alert (admins only), under the likely cause and fix.

Tapping it opens a **new Claude Code session** in the Claude app on your phone (a browser tab
elsewhere), on the `anbu101/scalp-app` repository, with a prompt filled in but **not sent**:

- which alert it was (its number), on which machine (by its portal label, never the licence key),
  which strategy, and when
- the alert message (token-shaped values hidden) and the known-cause rule, if one matched
- the steps: `./scalp-support alert <number>`, read the log around it, read CLAUDE.md and
  REPO_MAP.md, find the cause in the code, write any fix as an apply script on a new branch
- read only: never change settings or restart the machine

Read it, add anything you know, and press send only when the alert needs digging.

## Where the session runs

In Anthropic's cloud, on a fresh copy of the GitHub repository, not on your Mac. It reaches
the machine through the support door (`scalp-support`) with a **read-only support token** kept in
its cloud environment. That token can read logs, settings, health and alerts. The portal refuses
`set`, `restart` and `report` for it. Any fix still goes through you: as a branch with an apply
script, or with your own full token.

The repository is public, so a branch the session pushes is public too.

## One-time setup

1. **Make a read-only token.** On the portal (https://139-59-8-202.sslip.io) open any machine →
   Support → Actions. Under *Your support tokens*, set the label to `claude-cloud`, set **Can** to
   *read only (cloud Claude sessions)* and press **New token**. Copy the `sst_…` value. It is
   shown once and stays on the page until you leave it.
2. **Let Claude Code on the web use the repository.** On https://claude.ai/code, connect GitHub
   and install the Claude GitHub App for `anbu101/scalp-app` if you are asked to.
3. **Make the cloud environment.** In claude.ai/code, open the environment settings (the
   environment picker → add or edit an environment):
   - Name: `scalp-debug`
   - Network access: *Custom*, add `139-59-8-202.sslip.io` (keep the default package hosts)
   - Environment variables: `SCALP_SUPPORT_TOKEN=<the read-only sst_… token>`

   Paste the token there yourself. Never paste it in a chat or a prompt.
4. **Pick `scalp-debug`** in the session's environment picker before you press send. The link
   cannot choose the environment itself. If the app does not remember your last pick, choose it
   each time: without the token, `scalp-support` answers "a valid admin token is required".

## Check it

On the phone, start any session on the repository in `scalp-debug` and send
`run ./scalp-support machines`. It should list the fleet. Then try
`./scalp-support set <machine> global.trade_on off`; it must answer *this support token is read-only*.

## Turning it off

On the droplet, set `MONSRV_DEBUG_LINK=0` in the scalp-monitor service environment and restart it.
`MONSRV_DEBUG_REPO=owner/name` picks another repository. To cut the cloud session off, revoke the
`claude-cloud` token on the portal.
