# Telegram commands (TD-236, TG_COMMANDS_20261215; channel fix TG_CHANNEL_20261215)

The Fleet Monitor bot (@ScalpTerminalBot) answers commands in the chat where it posts the fleet's
alerts (the "Market Makers" channel) and in a private chat with it. The private chat is the easiest
place: type `/` there and Telegram shows the command menu. `/help` lists the commands anywhere. Commands go to a machine through the support door: signed and audited, and refused
when the user has switched remote support off.

| Command | What it does |
|---|---|
| `/status` | Every machine on one line: last seen, open legs, net today, LIVE strategies |
| `/status vps` | One machine: its strategies, mode, state, open legs, net; Kite logged in or not |
| `/pause vps` | No new trades on that machine (the app's global "Trading on" off). Open trades keep their stops and still exit |
| `/resume vps` | "Trading on" back on. It does not lift "No new trades today" (the Stop button or the loss limit on that machine): the answer then says so, and it is lifted on that machine's Dashboard |
| `/exitall vps` | The app's KILL on every LIVE strategy of that machine: close every live position in the strategy's own safe order, cancel its GTTs, check flat, then switch it to PAPER |
| `/update vps` | A VPS installs the version Min App Ver names (License Admin) and restarts; the bot says when it reports the new version (REMOTE_UPDATE_20261216, TD-255) |
| `/rollback vps` | A VPS goes back to the version it ran before |
| `/restart vps` | The app restarts (systemd on a VPS, the relauncher on a laptop) |
| `/help` | The list |

A machine is named by a unique part of its portal name (`vps`, `dhivakar mac`). When a name
matches several machines, the bot asks which one.

## Who is obeyed

Only a Telegram account linked to an enabled portal **admin**. To link yours:

1. Portal → any machine → Support → Actions → *Telegram commands* → **Get a link code**.
2. Within 10 minutes, open a **private chat** with @ScalpTerminalBot, press Start and send
   `/link <the 8 digits>`. Never post a code in the channel or a group. The bot cancels a code
   posted where others can see it.

Unlink in the same box. A Telegram account linked to a viewer, or not linked, is refused.

**In the channel:** a channel post doesn't say who wrote it, and only the channel's admins can post.
So a command posted there is accepted, and its **Yes** button is what's checked: the press must come
from a linked portal admin, and it is recorded as that admin. A subscriber who isn't linked can see
the posts, but their press is refused.

## Confirmation and timing

`/pause`, `/resume` and `/exitall` first ask with **Yes / Cancel**, answered within 60 seconds:
in a private chat by the sender, in the channel by any linked admin. The machine then picks the request up on its next report:

- about 5 s while it has open positions
- up to 30 s when idle

An `/exitall` request expires after 2 minutes, so an emergency exit never fires long after it was
asked. The bot posts the machine's answer. After an exit-all it also posts when the machine
reports 0 open legs, or warns after 3 minutes if it still has some.

`/update`, `/rollback` and `/restart` ask the same way. `/update` and `/rollback` are refused in market
hours (Mon–Fri 09:00–15:50 IST) or with a LIVE leg open, and `/restart` with a LIVE leg open; add
`force` (`/update vps force`) to do it anyway. A desktop app refuses `/update` and `/rollback`: it
updates from its own banner. After `/update` the bot waits up to 20 minutes for the machine to report
the new version. They need the app release after v12.0.78 on the machine.

`/pause` works as described from the app release after v12.0.116 (PAUSE_EXITS_20261224, DEF-243). On an
older app a paused machine also refuses its exits and stops: use `/resume` before you exit there.

`/exitall` needs the app release after v12.0.72 on the machine. An older app answers that it is too
old, and nothing happens there.

## Notes

- One reader per bot: the Fleet Monitor reads this bot's messages. The bot is also the app's bot on
  Anbu's Mac. The app's "send hi to find your chat" (Setup screen, Telegram settings) no longer sees
  new chats for this bot; type the chat id instead.
- Every command and answer is on the portal's audit trail and on the machine's Support → Audit tab.
- `MONSRV_NO_TGCMD=1` in the scalp-monitor service environment turns the commands off.
