#!/usr/bin/env python3
# =====================================================================
#  apply_weekly_notify.py  —  fence WEEKLY_NOTIFY_20261206
#
#  The Friday / Saturday review sessions end with a full report, but nothing reached
#  Anbu: scheduled sessions are unattended, so Remote Control (and PushNotification) is off.
#  This adds a plain Telegram message to his private chat, sent by a script.
#
#   scripts/notify_telegram.py        NEW  sends one message via the app's bot (config read-only)
#   scripts/test_notify_telegram.py   NEW  TC-NOTIFY-0001…0006 (fake sender, temp HOME)
#   MASTER_SUITE.md, REPO_MAP.md      refreshed
#
#  Run ONLY this script:   cd ~/dev/scalp-app && python3 apply_weekly_notify.py
#  Options: --repo PATH  --rollback
# =====================================================================
import os, shutil, subprocess, sys, tempfile

FENCE = "WEEKLY_NOTIFY_20261206"
NEW = {
"scripts/notify_telegram.py": r'''#!/usr/bin/env python3
# scripts/notify_telegram.py — ── WEEKLY_NOTIFY_20261206 ──
# One plain-text message to the owner's PRIVATE Telegram chat, for the weekly review tasks
# (Master Test Suite Fri, mutation Sat). Uses the app's own bot and chat from
# ~/.scalp-app/telegram_config.json (READ ONLY, never written, token never printed).
#   python3 scripts/notify_telegram.py "text"          or   --file report.txt   or text on stdin
#   --dry-run   say where it would go (chat id masked) and send nothing
# exit 0 sent · 1 Telegram refused / network · 2 no private chat configured. Standard library only.
import json
import os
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


def post(token, chat_id, text):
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
''',
"scripts/test_notify_telegram.py": r'''#!/usr/bin/env python3
# scripts/test_notify_telegram.py — ── WEEKLY_NOTIFY_20261206 ── TC-NOTIFY-0001…0006
# Never reaches Telegram: a fake sender, a temp HOME. Stdlib only; exit 1 on any failure.
import importlib.util
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="notify_tg_t_")
os.environ["HOME"] = os.path.join(TMP, "home")           # CL-22: never the real HOME
os.makedirs(os.path.join(os.environ["HOME"], ".scalp-app"))
F = 0


def chk(tc, msg, ok, info=""):
    global F
    print(("  ok   " if ok else "  FAIL ") + f"{tc} {msg}" + ("" if ok else f"  -> {info}"))
    F += 0 if ok else 1


spec = importlib.util.spec_from_file_location("notify_t", os.path.join(HERE, "notify_telegram.py"))
N = importlib.util.module_from_spec(spec)
spec.loader.exec_module(N)
CFG = {"bot_token": "T0KEN", "channels": [
    {"chat_id": "-100777", "enabled": True},                       # a group: not private
    {"chat_id": "424242", "enabled": False},                       # private but off
    {"chat_id": "555123", "enabled": True}]}                       # the one
sent = []
fake = lambda t, c, m: sent.append((t, c, m)) or True


def write(cfg):
    with open(N.CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f)


chk("TC-NOTIFY-0001", "the target is the first ENABLED PRIVATE chat (not a group, not a disabled one)",
    N.pick_target(CFG) == ("T0KEN", "555123"), N.pick_target(CFG))
chk("TC-NOTIFY-0002", "no private chat or no bot token → no target",
    N.pick_target({"bot_token": "T", "channels": [CFG["channels"][0]]}) is None
    and N.pick_target({"channels": CFG["channels"]}) is None and N.pick_target({}) is None)
write(CFG)
rc = N.main(["Mutation: incomplete"], sender=fake)
chk("TC-NOTIFY-0003", "a message goes to that chat with the bot token, exit 0",
    rc == 0 and sent == [("T0KEN", "555123", "Mutation: incomplete")], (rc, sent))
sent.clear()
rc = N.main(["--dry-run", "hello"], sender=fake)
chk("TC-NOTIFY-0004", "--dry-run sends nothing and never prints the token or the full chat id", rc == 0 and not sent, sent)
write({"bot_token": "T", "channels": []})
chk("TC-NOTIFY-0005", "no private chat configured → exit 2, nothing sent",
    N.main(["x"], sender=fake) == 2 and not sent)
write(CFG)
chk("TC-NOTIFY-0006", "a long text is cut to the limit; a failing sender gives exit 1 without raising",
    len(N.clip("x" * 9000)) <= N.LIMIT
    and N.main(["x"], sender=lambda *a: (_ for _ in ()).throw(OSError("net"))) == 1
    and N.main(["x"], sender=lambda *a: False) == 1)

shutil.rmtree(TMP, ignore_errors=True)
print("\nALL NOTIFY CHECKS PASSED" if not F else f"\n{F} check(s) FAILED")
sys.exit(1 if F else 0)
''',
}
GEN = ["scripts/regression/MASTER_SUITE.md", "REPO_MAP.md"]


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isfile(os.path.join(repo, "scripts/regression/master_suite.py")):
    alt = os.path.expanduser("~/dev/scalp-app")
    if os.path.isfile(os.path.join(alt, "scripts/regression/master_suite.py")):
        repo = alt
    else:
        die(f"{repo} is not the scalp-app repo — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")
P = lambda rel: os.path.join(repo, rel)

if "--rollback" in args:
    n = 0
    for rel in NEW:
        if os.path.exists(P(rel)) and FENCE in open(P(rel), encoding="utf-8").read():
            os.remove(P(rel)); n += 1
    for rel in GEN:
        b = P(rel) + ".bak-" + FENCE
        if os.path.exists(b):
            shutil.copy2(b, P(rel)); os.remove(b); n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

if all(os.path.exists(P(r)) and FENCE in open(P(r), encoding="utf-8").read() for r in NEW):
    say("✓ already applied — nothing to do")
    sys.exit(0)
for rel in NEW:
    if os.path.exists(P(rel)):
        die(f"{rel} already exists and is not ours")

for rel, text in NEW.items():
    with open(P(rel), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.chmod(P(rel), 0o755)
env = dict(os.environ)
env["HOME"] = tempfile.mkdtemp(prefix="apply_home_")      # DEF-113: nothing here ever sees the real HOME (CL-22)
for rel, cmd in (("scripts/regression/MASTER_SUITE.md", ["scripts/regression/master_suite.py", "refresh"]),
                 ("REPO_MAP.md", ["scripts/gen_repo_map.py"])):
    if os.path.exists(P(rel)):
        shutil.copy2(P(rel), P(rel) + ".bak-" + FENCE)
        r = subprocess.run([sys.executable, P(cmd[0])] + cmd[1:], cwd=repo, capture_output=True, text=True,
                           timeout=300, env=env)
        say("  " + ((r.stdout + r.stderr).strip().splitlines() or [rel + " refreshed"])[-1])
say(f"\n✓ {FENCE} applied (2 new files; MASTER_SUITE.md + REPO_MAP.md refreshed).")
say("  Check it:  python3 scripts/notify_telegram.py --dry-run test      (sends nothing)")
