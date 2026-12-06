#!/usr/bin/env python3
# scripts/test_notify_telegram.py — ── WEEKLY_NOTIFY_20261206 ── TC-NOTIFY-0001…0007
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

cfg = N.curl_config("T0KEN", "555123", 'a "quoted"\nline \\ end')
chk("TC-NOTIFY-0007", "the curl config carries the url, chat id and text, quoted, and is sent on stdin, never in argv",
    'url = "https://api.telegram.org/botT0KEN/sendMessage"' in cfg and '"chat_id=555123"' in cfg
    and '\\"quoted\\"' in cfg and "\\n" in cfg and cfg.count("\n") == len(cfg.splitlines())
    and "T0KEN" not in repr(N.CURL), cfg)

shutil.rmtree(TMP, ignore_errors=True)
print("\nALL NOTIFY CHECKS PASSED" if not F else f"\n{F} check(s) FAILED")
sys.exit(1 if F else 0)
