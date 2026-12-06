#!/usr/bin/env python3
# scripts/notify_telegram.py — ── WEEKLY_NOTIFY_20261206 ──
# One plain-text message to the owner's PRIVATE Telegram chat, for the weekly review tasks
# (Master Test Suite Fri, mutation Sat). Uses the app's own bot and chat from
# ~/.scalp-app/telegram_config.json (READ ONLY, never written, token never printed).
#   python3 scripts/notify_telegram.py "text"          or   --file report.txt   or text on stdin
#   --dry-run   say where it would go (chat id masked) and send nothing
# exit 0 sent · 1 Telegram refused / network · 2 no private chat configured. Standard library only.
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request

CONFIG = os.path.join(os.path.expanduser("~"), ".scalp-app", "telegram_config.json")
LIMIT = 3500                                            # Telegram's cap is 4096


def pick_target(cfg):
    """(bot_token, chat_id) of the first enabled PRIVATE chat (personal flag, else a positive id), or None."""
    token = (cfg or {}).get("bot_token") or ""
    for c in (cfg or {}).get("channels") or []:
        cid = str(c.get("chat_id") or "").strip()
        private = c.get("personal") if c.get("personal") is not None else (cid.isdigit() and int(cid) > 0)
        if token and cid and c.get("enabled") and private:
            return token, cid
    return None


def clip(text):
    text = (text or "").strip()
    return text if len(text) <= LIMIT else text[:LIMIT - 20].rstrip() + "\n… (cut, see report)"


CURL = "/usr/bin/curl"          # NOTIFY_CURL_20261206: uses the macOS keychain; python.org Python has no CA bundle


def curl_config(token, chat_id, text):
    """A curl config file (read from stdin, so the token is never on the command line)."""
    q = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t") + '"'
    return "\n".join(["silent", "fail", "max-time = 20",
                      "url = " + q(f"https://api.telegram.org/bot{token}/sendMessage"),
                      "data-urlencode = " + q("chat_id=" + str(chat_id)),
                      "data-urlencode = " + q("text=" + text),
                      "data-urlencode = " + q("disable_web_page_preview=true")]) + "\n"


def post(token, chat_id, text):
    if os.path.exists(CURL):
        r = subprocess.run([CURL, "-K", "-"], input=curl_config(token, chat_id, text), capture_output=True,
                           text=True, timeout=30)
        return r.returncode == 0
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text, "disable_web_page_preview": "true"}).encode()
    with urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data),
                                timeout=20) as r:
        return r.status == 200


def main(argv, sender=post):
    dry = "--dry-run" in argv
    argv = [a for a in argv if a != "--dry-run"]
    if argv[:1] == ["--file"] and len(argv) > 1:
        text = open(argv[1], encoding="utf-8").read()
    elif argv:
        text = " ".join(argv)
    else:
        text = sys.stdin.read()
    try:
        with open(CONFIG, encoding="utf-8") as f:
            target = pick_target(json.load(f))
    except (OSError, ValueError):
        target = None
    if not target:
        print("notify_telegram: no enabled private chat in ~/.scalp-app/telegram_config.json", file=sys.stderr)
        return 2
    if not text.strip():
        print("notify_telegram: empty message", file=sys.stderr)
        return 1
    token, chat = target
    if dry:
        print(f"would send {len(clip(text))} chars to chat …{chat[-3:]}")
        return 0
    try:
        ok = sender(token, chat, clip(text))
    except Exception as e:                              # never print the URL: it holds the token
        print(f"notify_telegram: send failed ({type(e).__name__})", file=sys.stderr)
        return 1
    print("sent" if ok else "notify_telegram: Telegram refused the message", file=None if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
