# monitor_server/test_tg_commands.py — ── TG_COMMANDS_20261215 ── (TD-236) TC-TGCMD-0001..0014
# ── REMOTE_UPDATE_20261216 ── (TD-255) TC-TGCMD-0015..0018 /update, /rollback, /restart
# ── PAUSE_EXITS_20261224 ── (DEF-243) TC-PAUSE-0030 what the Trading switch does, said the same everywhere
# Telegram commands in the admins' group: /link, /status, /pause, /resume, /exitall with a confirm button, sent to
# the machine through the support door. ── TG_CHANNEL_20261215 ── (DEF-178) also a CHANNEL (posts without a sender)
# and a private chat; /link only in a private chat; the '/' menu. Fake Telegram (no network), throw-away databases.
#   python3 monitor_server/test_tg_commands.py
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="tgcmd_"))
(TMP / "secrets").mkdir()
os.environ.update(MONSRV_DB=str(TMP / "monitor.db"), MONSRV_LICENSE_DB=str(TMP / "licenses.db"),
                  MONSRV_SECRETS_DIR=str(TMP / "secrets"), MONSRV_LICENSE_TELEGRAM=str(TMP / "tg.json"),
                  MONSRV_INSECURE_COOKIE="1", MONSRV_NO_WATCHER="1", MONSRV_LATEST_URLS="", MONSRV_NEW_MACHINES="auto")
(TMP / "secrets" / "monitor.json").write_text(json.dumps({"bot_token": "1:FAKE", "telegram_targets": [{"chat_id": "-100777"}]}))
sys.path.insert(0, str(HERE))
with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)")
    c.execute("INSERT INTO licenses VALUES ('SCLP-RAVI-AAAA-BBBB', 'Ravi VPS', 'STANDARD', 'HW-RAVI', 0)")
    c.execute("INSERT INTO licenses VALUES ('SCLP-RAVI-CCCC-DDDD', 'Ravi Mac', 'STANDARD', 'HW-RAVI2', 0)")

import socket       # noqa: E402
import threading    # noqa: E402
import httpx        # noqa: E402
import uvicorn      # noqa: E402
import auth          # noqa: E402
import relay         # noqa: E402
import server        # noqa: E402
import store         # noqa: E402
import support       # noqa: E402
import tg_commands as T   # noqa: E402

relay._ensure_worker = lambda: None
RESULTS = []


def check(tc, ok, what, extra=""):
    RESULTS.append(bool(ok))
    print(("  PASS" if ok else "  FAIL") + f"  {tc} {what}" + ("" if ok else f"  [{str(extra)[:500]}]"))


CALLS = []


def fake_api(token, method, params=None, timeout=10):
    CALLS.append((method, params or {}))
    if method == "sendMessage":
        return True, {"message_id": 500 + len(CALLS)}
    return True, True


T._api = fake_api
T._me.update({"username": "ScalpTerminalBot"})
_s = socket.socket(); _s.bind(("127.0.0.1", 0)); PORT = _s.getsockname()[1]; _s.close()
uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=uv.run, daemon=True).start()
for _ in range(100):
    if uv.started:
        break
    time.sleep(0.05)
web = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=10, follow_redirects=False)
now = time.time()
for key, mid in (("SCLP-RAVI-AAAA-BBBB", "HW-RAVI"), ("SCLP-RAVI-CCCC-DDDD", "HW-RAVI2")):
    web.post("/api/v1/ingest", json={"key": key, "machine_id": mid, "app_version": "12.0.73", "epoch": "E1", "events": []})
with store.conn() as c:
    c.execute("INSERT OR REPLACE INTO snapshot (device_key, ts, data) VALUES (?,?,?)",
              ("SCLP-RAVI-AAAA-BBBB", now, json.dumps({"broker": {"logged_in": True}, "totals": {"net": -1234.5, "realised": -2000,
               "unrealised": 765.5, "open_legs": 3}, "rows": [{"id": "IC_V4", "codename": "Icefield", "mode": "LIVE", "state": "OPEN",
               "open_legs": 3, "net": -1234.5}]})))
ADMIN_SEC = auth.add_user("anbu", "admin-pass-12345", "admin")
auth.add_user("viewer1", "viewer-pass-12345", "viewer")
CFG = relay.config()
ANBU = {"id": 111, "first_name": "Anbu"}
STRANGER = {"id": 222, "first_name": "Someone"}
_u = [0]


def msg(text, frm=ANBU, chat="-100777", age=0, ctype="supergroup"):
    _u[0] += 1
    return {"update_id": _u[0], "message": {"message_id": 900 + _u[0], "date": int(time.time() - age), "text": text,
                                             "chat": {"id": int(chat), "type": ctype}, "from": frm}}


def dm(text, frm=ANBU):   # a private chat with the bot
    return msg(text, frm=frm, chat=str(frm["id"]), ctype="private")


def post(text, chat="-100777", age=0):   # a channel post: no sender
    _u[0] += 1
    return {"update_id": _u[0], "channel_post": {"message_id": 700 + _u[0], "date": int(time.time() - age), "text": text,
                                                  "chat": {"id": int(chat), "type": "channel", "title": "Market Makers"},
                                                  "sender_chat": {"id": int(chat)}}}


def press(data, frm=ANBU):
    _u[0] += 1
    return {"update_id": _u[0], "callback_query": {"id": f"cb{_u[0]}", "data": data, "from": frm,
                                                    "message": {"message_id": 77, "chat": {"id": -100777}}}}


def said():
    return [p.get("text", "") for m, p in CALLS if m in ("sendMessage", "editMessageText")]


SPAWNED = []
spawn = lambda f, *a: SPAWNED.append((f, a))   # noqa: E731

# ── TC-TGCMD-0001 not linked → refused; outside the alert chat or old → ignored
CALLS.clear()
r1 = T.handle_update(msg("/status"), CFG, spawn=spawn)
r2 = T.handle_update(msg("/exitall vps", chat="-100999"), CFG, spawn=spawn)
r3 = T.handle_update(msg("/status", age=600), CFG, spawn=spawn)
r4 = T.handle_update(msg("/status@OtherBot"), CFG, spawn=spawn)
ok = (r1 == "refused: not linked" and "Not linked" in said()[0] and r2 == "ignored: not an alert chat"
      and r3 == "ignored: old" and r4 == "ignored: another bot" and len(said()) == 1)
check("TC-TGCMD-0001", ok, "a command from a Telegram account not linked to a portal admin is refused with how to link; "
      "commands outside the alert chats, older than 2 minutes or addressed to another bot are ignored", (r1, r2, r3, r4, said()))

# ── TC-TGCMD-0002 linking: the portal gives a code; /link binds; a wrong or used code fails; a viewer cannot link to commands
code = T.new_link_code("anbu")
CALLS.clear()
bad = T.handle_update(dm("/link 00000000"), CFG, spawn=spawn)
good = T.handle_update(dm(f"/link {code}"), CFG, spawn=spawn)
again = T.handle_update(dm(f"/link {code}", frm=STRANGER), CFG, spawn=spawn)
vcode = T.new_link_code("viewer1")
T.handle_update(dm(f"/link {vcode}", frm={"id": 333, "first_name": "V"}), CFG, spawn=spawn)
vstat = T.handle_update(msg("/status", frm={"id": 333, "first_name": "V"}), CFG, spawn=spawn)
ok = (bad == "link refused" and good == "link ok" and again == "link refused" and T.admin_for(111) == "anbu"
      and T.admin_for(222) is None and vstat == "refused: not linked" and "Linked to portal admin <b>anbu</b>" in "\n".join(said()))
check("TC-TGCMD-0002", ok, "/link with the portal's one-time code ties the Telegram account to that admin; a wrong or used code "
      "is refused; an account linked to a viewer is not obeyed", (bad, good, again, vstat))

# ── TC-TGCMD-0003 /status
CALLS.clear()
T.handle_update(msg("/status"), CFG, spawn=spawn)
T.handle_update(msg("/status vps"), CFG, spawn=spawn)
T.handle_update(msg("/status ravi"), CFG, spawn=spawn)
s = said()
ok = (len(s) == 3 and "Ravi VPS" in s[0] and "Ravi Mac" in s[0] and "3 open legs" in s[0] and "LIVE: Icefield" in s[0]
      and "−₹1,234" in s[0] and "Icefield (IC_V4) LIVE" in s[1] and "Kite logged in" in s[1] and "Which machine?" in s[2])
check("TC-TGCMD-0003", ok, "/status lists every machine (seen, open legs, net today, LIVE strategies); /status <machine> its "
      "strategies; an ambiguous name asks which machine", s)

# ── TC-TGCMD-0004 /pause asks with buttons; only the asker can press; Yes sends set global.trade_on off
CALLS.clear()
T.handle_update(msg("/pause vps"), CFG, spawn=spawn)
ask_p = [p for m, p in CALLS if m == "sendMessage"][-1]
btns = ask_p["reply_markup"]["inline_keyboard"][0]
nonce = btns[0]["callback_data"].split(":")[1]
other = T.handle_update(press(btns[0]["callback_data"], frm=STRANGER), CFG, spawn=spawn)
SPAWNED.clear()
yes = T.handle_update(press(btns[0]["callback_data"]), CFG, spawn=spawn)
reqs = support.listing("SCLP-RAVI-AAAA-BBBB", None, limit=5)
ok = ("pause new trades on <b>Ravi VPS</b>" in ask_p["text"] and "Open trades keep their stops and still exit" in ask_p["text"]   # ── PAUSE_EXITS_20261224 ──
      and other == "refused: not the asker" and yes == "sent pause" and len(reqs) == 1
      and reqs[0]["kind"] == "set" and reqs[0]["args"] == {"path": "global.trade_on", "value": False}
      and reqs[0]["via"] == "telegram" and reqs[0]["by"] == "anbu" and len(SPAWNED) == 1)
check("TC-TGCMD-0004", ok, "/pause <machine> asks first with Yes / Cancel; another member's press is refused; Yes queues "
      "'set global.trade_on = off' for that machine as the linked admin, via telegram", (ask_p.get("text"), other, yes, reqs[:1]))

# ── TC-TGCMD-0005 the answer is posted back
f, a = SPAWNED[0]
rid = a[4]
support.store_results("SCLP-RAVI-AAAA-BBBB", [{"id": rid, "ok": True, "kind": "set", "ts": time.time(),
                                                "data": {"setting": "global.trade_on", "before": True, "after": False}}])
CALLS.clear()
f(*a, sleep=lambda s: None)
ok = said() and "Trading on True → False" in said()[-1] and "Open trades keep their stops and still exit" in said()[-1]
check("TC-TGCMD-0005", ok, "the machine's answer is posted back under the command: 'Trading on True → False'", said())

# ── TC-TGCMD-0006 Cancel and expiry
CALLS.clear()
T.handle_update(msg("/resume vps"), CFG, spawn=spawn)
cb = [p for m, p in CALLS if m == "sendMessage"][-1]["reply_markup"]["inline_keyboard"][0]
cancel = T.handle_update(press(cb[1]["callback_data"]), CFG, spawn=spawn)
T.handle_update(msg("/resume vps"), CFG, spawn=spawn)
cb2 = [p for m, p in CALLS if m == "sendMessage"][-1]["reply_markup"]["inline_keyboard"][0]
late = T.handle_update(press(cb2[0]["callback_data"]), CFG, now=time.time() + 61, spawn=spawn)
n_req = len(support.listing("SCLP-RAVI-AAAA-BBBB", None, limit=10))
ok = cancel == "cancelled" and late == "refused: expired" and n_req == 1
check("TC-TGCMD-0006", ok, "Cancel sends nothing; a Yes pressed after 60 s is refused as expired and sends nothing", (cancel, late, n_req))

# ── TC-TGCMD-0007 /exitall: the warning, a 'kill' request that lives 2 minutes, flat watch
CALLS.clear()
SPAWNED.clear()
T.handle_update(msg("/exitall vps"), CFG, spawn=spawn)
ask_x = [p for m, p in CALLS if m == "sendMessage"][-1]
T.handle_update(press(ask_x["reply_markup"]["inline_keyboard"][0][0]["callback_data"]), CFG, spawn=spawn)
kr = [r for r in support.listing("SCLP-RAVI-AAAA-BBBB", ["kill"], limit=5)]
f, a = SPAWNED[0]
support.store_results("SCLP-RAVI-AAAA-BBBB", [{"id": kr[0]["id"], "ok": True, "kind": "kill", "ts": time.time(),
                                                "data": {"started": ["IC_V4"], "open_live_legs": 3}}])
with store.conn() as c:
    c.execute("UPDATE snapshot SET ts=?, data=? WHERE device_key=?", (time.time() + 5, json.dumps({"totals": {"open_legs": 0}, "rows": []}),
                                                                      "SCLP-RAVI-AAAA-BBBB"))
CALLS.clear()
f(*a, sleep=lambda s: None)
ok = ("EXIT ALL live positions on <b>Ravi VPS</b>" in ask_x["text"] and "switched to PAPER" in ask_x["text"]
      and len(kr) == 1 and kr[0]["args"] == {"confirm": True} and kr[0]["exp"] - kr[0]["created"] <= 121
      and "KILL started for IC_V4" in said()[0] and "reports flat" in said()[-1])
check("TC-TGCMD-0007", ok, "/exitall warns what KILL does, queues one confirmed 'kill' request that expires in 2 minutes, "
      "posts 'KILL started for …' and then 'reports flat' once the machine's report shows 0 open legs",
      (ask_x.get("text"), kr[:1], said()))

# ── TC-TGCMD-0008 answers for an old app, an offline machine, nothing LIVE
p = {"cmd": "exitall", "label": "Ravi VPS"}
t_old = T.result_text(p, {"status": "done", "result": {"ok": False, "error": "unknown kind 'kill'"}})
t_off = T.result_text(p, {"status": "expired", "result": None})
t_none = T.result_text(p, {"status": "done", "result": {"ok": True, "data": {"started": []}}})
t_off2 = T.result_text(p, {"status": "done", "result": {"ok": False, "error": "remote support is switched off on this machine"}})
ok = ("too old for /exitall" in t_old and "did not pick the request up" in t_off and "Kite app" in t_off
      and "nothing LIVE to exit" in t_none and "remote support is switched off" in t_off2)
check("TC-TGCMD-0008", ok, "the answer says so when the machine's app is too old for /exitall, did not pick the request up "
      "in time, had nothing LIVE, or has remote support switched off", (t_old, t_off, t_none, t_off2))

# ── TC-TGCMD-0009 the portal: link code (page does not live-refresh), linked list, unlink; kill refused for read-only tokens
sess = auth.login("anbu", "admin-pass-12345", auth.totp_at(ADMIN_SEC, int(time.time() // 30)), "127.0.0.1")
ok9 = False
extra = ""
if sess:
    web.cookies.set(auth.COOKIE, sess["token"])
    csrf = auth.session(sess["token"])["csrf"]
    pg = web.post("/machine/SCLP-RAVI-AAAA-BBBB/support/token", data={"csrf": csrf, "action": "tglink"})
    m = re.search(r'<div class="tok">(\d{8})</div>', pg.text)
    actions = web.get("/machine/SCLP-RAVI-AAAA-BBBB/support?tab=actions").text
    un = web.post("/machine/SCLP-RAVI-AAAA-BBBB/support/token", data={"csrf": csrf, "action": "tgunlink", "tg_user_id": "111"})
    ro = support.new_token("anbu", "cloud", scope="read")
    k_ro = web.post("/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask", headers={"Authorization": f"Bearer {ro}"},
                    json={"kind": "kill", "args": {"confirm": True}})
    ok9 = (m is not None and "<main data-live" not in pg.text and "TELEGRAM COMMANDS" in actions and "Anbu" in actions
           and un.status_code == 303 and T.admin_for(111) is None and k_ro.status_code == 403)
    extra = (bool(m), "<main data-live" in pg.text, "TELEGRAM COMMANDS" in actions, un.status_code, T.admin_for(111), k_ro.status_code)
check("TC-TGCMD-0009", ok9, "Support → Actions: 'Get a link code' shows an 8-digit code on a page that does not live-refresh; "
      "the box lists the linked Telegram account and Unlink removes it; a read-only token cannot ask for 'kill'", extra)

# ── TC-TGCMD-0010 kill requests: confirm required; the summary; the poller stays off in tests
try:
    support.clean_args("kill", {})
    no_confirm = False
except ValueError:
    no_confirm = True
ok = (no_confirm and support.clean_args("kill", {"confirm": True}) == {"confirm": True}
      and support.summary("kill", {"confirm": True}).startswith("exit all") and T._started[0] is False)
check("TC-TGCMD-0010", ok, "a 'kill' request needs confirm: true; it reads 'exit all (KILL)'; the Telegram poller does not "
      "start in tests (MONSRV_NO_WATCHER)", (no_confirm, T._started[0]))

# ── TC-TGCMD-0011 the poller: getUpdates with the offset after each update; a refusal (e.g. another reader) backs off
class _Stop(Exception):
    pass


T.handle_update(dm(f"/link {T.new_link_code('anbu')}"), CFG, spawn=spawn)   # TC-0009 unlinked it
polls = []
_seq = [msg("/status")]


def loop_api(token, method, params=None, timeout=10):
    CALLS.append((method, params or {}))
    if method == "getUpdates":
        polls.append(dict(params or {}))
        if len(polls) == 1:
            return True, list(_seq)
        if len(polls) == 2:
            return False, "Conflict: terminated by other getUpdates request"
        raise _Stop()
    if method == "sendMessage":
        return True, {"message_id": 1}
    return True, {"username": "ScalpTerminalBot"}


T._menu_set[0] = False
naps = []
_keep_loop = (T._api, T.time.sleep)
T._api = loop_api
T.time.sleep = lambda s: naps.append(s)
CALLS.clear()
try:
    T._loop()
except _Stop:
    pass
T._api, T.time.sleep = _keep_loop
LOOP_CALLS = list(CALLS)
ok = (len(polls) == 3 and "offset" not in polls[0] and polls[1].get("offset") == _seq[0]["update_id"] + 1
      and polls[2].get("offset") == _seq[0]["update_id"] + 1 and polls[0]["timeout"] == 25
      and polls[0]["allowed_updates"] == ["message", "channel_post", "callback_query"]
      and any(m == "sendMessage" and "Fleet" in p.get("text", "") for m, p in CALLS) and 60 in naps)
check("TC-TGCMD-0011", ok, "the poller long-polls getUpdates (25 s, messages and button presses only), confirms each update "
      "with the next offset, answers the command, and backs off 60 s when Telegram says another reader has the bot",
      (polls, naps))

# ── TC-TGCMD-0012 /link outside a private chat: refused and the code cancelled
code12 = T.new_link_code("anbu")
CALLS.clear()
r12a = T.handle_update(post(f"/link {code12}"), CFG, spawn=spawn)
r12b = T.handle_update(dm(f"/link {code12}", frm={"id": 444, "first_name": "Eve"}), CFG, spawn=spawn)
code12b = T.new_link_code("anbu")
r12c = T.handle_update(msg(f"/link {code12b}"), CFG, spawn=spawn)
ok = (r12a == "refused: link outside a private chat" and "I cancelled that one" in said()[0] and "private chat" in said()[0]
      and r12b == "link refused" and T.admin_for(444) is None and r12c == "refused: link outside a private chat")
check("TC-TGCMD-0012", ok, "/link posted in the channel or a group is refused and that code is cancelled (nobody who saw it "
      "can use it); the reply says to send it in a private chat with the bot", (r12a, r12b, r12c, said()[:1]))

# ── TC-TGCMD-0013 a channel post: answered; pause asks; only a linked admin's press counts
CALLS.clear()
SPAWNED.clear()
r13s = T.handle_update(post("/status"), CFG, spawn=spawn)
r13 = T.handle_update(post("/pause ravi vps"), CFG, spawn=spawn)
q13 = [p for m, p in CALLS if m == "sendMessage"][-1]
cb13 = q13["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
n0 = len(support.listing("SCLP-RAVI-AAAA-BBBB", ["set"], limit=50))
r13x = T.handle_update(press(cb13, frm=STRANGER), CFG, spawn=spawn)
r13y = T.handle_update(press(cb13), CFG, spawn=spawn)
last = support.listing("SCLP-RAVI-AAAA-BBBB", ["set"], limit=50)
old = T.handle_update(post("/status", age=600), CFG, spawn=spawn)
other = T.handle_update(post("/status", chat="-100999"), CFG, spawn=spawn)
ok = (r13s == "status" and "Fleet" in said()[0] and r13 == "asked pause" and "A linked portal admin answers" in q13["text"]
      and r13x == "refused: not linked" and r13y == "sent pause" and len(last) == n0 + 1 and last[0]["by"] == "anbu"
      and last[0]["args"] == {"path": "global.trade_on", "value": False} and old == "ignored: old"
      and other == "ignored: not an alert chat")
check("TC-TGCMD-0013", ok, "the alert chat is a channel: /status posted there is answered; /pause asks with Yes / Cancel; "
      "a press by someone not linked is refused; a linked admin's press sends it, recorded as that admin; old posts and "
      "other channels are ignored", (r13s, r13, r13x, r13y, len(last) - n0, old, other))

# ── TC-TGCMD-0014 a private chat with the bot: a linked admin's commands work there; the "/" menu is registered
CALLS.clear()
r14 = T.handle_update(dm("/status vps"), CFG, spawn=spawn)
r14b = T.handle_update(dm("/status", frm=STRANGER), CFG, spawn=spawn)
r14h = T.handle_update(dm("/help"), CFG, spawn=spawn)
menu = [p for m, p in LOOP_CALLS if m == "setMyCommands"]
names = [c["command"] for c in (menu[0]["commands"] if menu else [])]
ok = (r14 == "status" and "Ravi VPS" in said()[0] and r14b == "refused: not linked" and r14h == "help"
      and "/exitall" in said()[-1] and names == ["status", "pause", "resume", "exitall", "update", "rollback", "restart", "link", "help"])   # ── REMOTE_UPDATE_20261216 ──
check("TC-TGCMD-0014", ok, "in a private chat with the bot a linked admin's commands work and others are refused; "
      "/help lists every command; the poller registers the commands for Telegram's '/' menu", (r14, r14b, r14h, names))

uv.should_exit = True
# ── REMOTE_UPDATE_20261216 (TD-255) /update, /rollback, /restart ─────────────────────────────────
KEY15 = "SCLP-RAVI-AAAA-BBBB"


def ask_yes(text):
    CALLS.clear()
    SPAWNED.clear()
    T.handle_update(msg(text), CFG, spawn=spawn)
    q = [p for m, p in CALLS if m == "sendMessage"][-1]
    r = T.handle_update(press(q["reply_markup"]["inline_keyboard"][0][0]["callback_data"]), CFG, spawn=spawn)
    return q, r


q15, y15 = ask_yes("/update vps")
r15 = support.listing(KEY15, ["update"], limit=5)
q15f, y15f = ask_yes("/update ravi vps force")
r15f = support.listing(KEY15, ["update"], limit=5)
ok = ("🔄" in q15["text"] and "update <b>Ravi VPS</b>?" in q15["text"] and "Min App Ver" in q15["text"]
      and "Refused in market hours" in q15["text"] and y15 == "sent update" and r15 and r15[0]["args"] == {}
      and "<b>force</b>" in q15f["text"] and y15f == "sent update" and r15f[0]["args"] == {"confirm": True}
      and q15["reply_markup"]["inline_keyboard"][0][0]["text"] == "✅ Yes, update")
check("TC-TGCMD-0015", ok, "/update <machine> asks first (runs vX, installs Min App Ver, refused in market hours / with LIVE "
      "legs unless 'force'); Yes queues an 'update' request; '/update <machine> force' sends confirm: true",
      (q15["text"], y15, r15[:1], q15f["text"], r15f[:1]))

q16, y16 = ask_yes("/rollback vps")
q16r, y16r = ask_yes("/restart vps force")
rb16 = support.listing(KEY15, ["rollback"], limit=5)
rs16 = support.listing(KEY15, ["restart"], limit=5)
ok = (y16 == "sent rollback" and rb16 and rb16[0]["args"] == {} and "✅ Yes, roll back" in json.dumps(q16, ensure_ascii=False)
      and y16r == "sent restart" and rs16 and rs16[0]["args"] == {"confirm": True} and "🔁" in q16r["text"])
check("TC-TGCMD-0016", ok, "/rollback <machine> queues 'rollback'; /restart <machine> force queues 'restart' with confirm",
      (y16, rb16[:1], y16r, rs16[:1]))

P = {"cmd": "update", "label": "Ravi VPS", "key": KEY15}
t_ok = T.result_text(P, {"status": "done", "result": {"ok": True, "data": {"from_version": "12.0.78", "to_version": "12.0.79",
                                                                          "open_live_legs": 0}}})
t_mh = T.result_text(P, {"status": "done", "result": {"ok": False, "error": "refused: market hours (09:00–15:35 IST) — update "
                                                                           "restarts the app; send confirm: true to do it anyway"}})
t_old = T.result_text(P, {"status": "done", "result": {"ok": False, "error": "unknown kind"}})
ok = ("updating v12.0.78 → <b>v12.0.79</b>" in t_ok and "I'll say when it is back" in t_ok
      and "market hours" in t_mh and "<code>/update Ravi VPS force</code>" in t_mh
      and "too old for /update" in t_old)
check("TC-TGCMD-0017", ok, "the answer: 'updating v12.0.78 → v12.0.79'; a market-hours refusal says to add force; an app "
      "without remote updates is called too old", (t_ok, t_mh, t_old))

ask_yes("/update vps force")
f, a = SPAWNED[0]
rid18 = a[4]
support.store_results(KEY15, [{"id": rid18, "ok": True, "kind": "update", "ts": time.time(),
                               "data": {"from_version": "12.0.78", "to_version": "12.0.79", "open_live_legs": 0}}])
clk = [time.time()]
with store.conn() as c:
    c.execute("UPDATE devices SET app_version='12.0.79', last_seen=? WHERE key=?", (clk[0] + 60, KEY15))
CALLS.clear()
f(*a, sleep=lambda s: clk.__setitem__(0, clk[0] + s), clock=lambda: clk[0])
back = said()[:]
ask_yes("/update vps force")
f, a = SPAWNED[0]
support.store_results(KEY15, [{"id": a[4], "ok": True, "kind": "update", "ts": time.time(),
                               "data": {"from_version": "12.0.79", "to_version": "12.0.80", "open_live_legs": 0}}])
CALLS.clear()
clk[0] = time.time()
f(*a, sleep=lambda s: clk.__setitem__(0, clk[0] + s), clock=lambda: clk[0])
stuck = said()[:]
ok = (len(back) == 2 and "updating" in back[0] and "is back on <b>v12.0.79</b>" in back[1]
      and len(stuck) == 2 and "still reports v12.0.79" in stuck[1] and "wanted v12.0.80" in stuck[1])
check("TC-TGCMD-0018", ok, "after /update the bot watches the machine's reports: 'is back on v12.0.79' when it reports the "
      "new version, else 'still reports vX after 20 min' with where to look", (back, stuck))

# ── PAUSE_EXITS_20261224 ── (DEF-243) every place that describes the Trading switch says the same thing
REPO = HERE.parent
WORDS = "keep their stops and still exit"
places = {"Telegram /help": T.HELP, "portal: Telegram box": (HERE / "pages.py").read_text(encoding="utf-8").split("def _tg_box")[1].split("def ")[0],
          "portal: Settings tab": (HERE / "pages.py").read_text(encoding="utf-8").split("Trading switch: <b")[1][:400],
          "docs/TELEGRAM_COMMANDS.md": (REPO / "docs/TELEGRAM_COMMANDS.md").read_text(encoding="utf-8"),
          "app: Connections page": (REPO / "frontend/src/pages/Connections.jsx").read_text(encoding="utf-8"),
          "app: Fleet Support": (REPO / "frontend/src/pages/FleetSupport.jsx").read_text(encoding="utf-8")}
missing = [k for k, v in places.items() if WORDS not in v]
old = [k for k, v in places.items() if "strategy from entering" in v or "on the machine from entering" in v]
check("TC-PAUSE-0030", not missing and not old, "the Trading switch is described the same everywhere (Telegram help, portal, "
      "docs, Connections page, Fleet Support): it stops new trades; open trades keep their stops and still exit",
      {"without the words": missing, "old words": old})


n_ok = sum(RESULTS)
print(f"\n{n_ok} passed, {len(RESULTS) - n_ok} failed")
sys.exit(0 if all(RESULTS) else 1)
