"""── TG_COMMANDS_20261215 ── (TD-236) Telegram commands in the admins' group, through the support door.

The Fleet Monitor bot (the one that posts the fleet's alerts) reads the commands sent to it in the chats it posts
to (monitor.json telegram_targets: a group or a CHANNEL) and in a private chat with it, and answers there:

  /status [machine]     every machine in one line each, or one machine's strategies (from its latest report;
                        nothing is asked of the machine)
  /pause <machine>      no new trades on that machine (the app's global "Trading on" switch off); open
                        trades keep their stops and still exit (── PAUSE_EXITS_20261224 ──, DEF-243)
  /resume <machine>     "Trading on" back on
  /exitall <machine>    the app's KILL on every LIVE strategy of that machine: close every live position in
                        the strategy's own safe order, cancel its GTTs, verify flat, then switch it to PAPER
  /update <machine>     ── REMOTE_UPDATE_20261216 ── (TD-255) a VPS installs Min App Ver and restarts (refused in market hours
                        or with LIVE legs open; add "force" to do it anyway); I say when it is back on the new version
  /rollback <machine>   a VPS goes back to the version it ran before (same guards)
  /restart <machine>    the app restarts (refused with LIVE legs open unless "force")
  /link CODE            tie your Telegram account to your portal admin (code from Support → Actions) — ONLY in a
                        private chat with the bot; a code posted in a group or channel is cancelled
  /help

── TG_CHANNEL_20261215 ── (DEF-178) the alert chat is a channel: a channel post has no sender, so a command posted
there is accepted (only the channel's admins can post) and the Yes button is checked instead — the press says who
pressed, and it must be a linked portal admin. setMyCommands puts the commands in Telegram's "/" menu.

Only a Telegram account linked to an enabled portal ADMIN is obeyed. /pause, /resume and /exitall ask first with
a button that only the sender (in a channel: any linked admin) can press, within 60 s; the request then goes to the machine like any support
request (signed, audited, refused when the user switched remote support off) and the answer is posted back.
An /exitall request lives 2 minutes, not 10: an emergency exit must not fire long after it was asked.

One poller per bot: this process reads the bot's updates (getUpdates with an offset). No app polls this bot.
MONSRV_NO_TGCMD=1 turns the poller off (tests).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

import auth
import relay
import store
import support

CONFIRM_S = 60
MSG_MAX_AGE_S = 120          # a command older than this (a backlog after a restart) is ignored
WATCH_S = 150                # how long to wait for the machine's answer
FLAT_WATCH_S = 180           # after an exit-all: how long to watch the machine's report for flat
CODE_TTL_S = 600
KILL_AGE_S = 120             # an exit-all request expires after 2 minutes
ACTIONS = {"pause": "pause new trades on", "resume": "resume new trades on", "exitall": "EXIT ALL live positions on",
           "update": "update", "rollback": "roll back", "restart": "restart"}   # ── REMOTE_UPDATE_20261216 ──
UPDATE_WATCH_S = 20 * 60     # ── REMOTE_UPDATE_20261216 ── how long to wait for the machine to report the new version
FORCE_WORDS = ("force", "now")
HELP = ("<b>Fleet commands</b>\n"
        "/status — every machine\n/status <i>machine</i> — its strategies\n"
        "/pause <i>machine</i> — no new trades (open trades keep their stops and still exit)\n"
        "/resume <i>machine</i> — new trades again\n"
        "/exitall <i>machine</i> — KILL every LIVE strategy: close all, verify flat, switch to PAPER\n"
        "/update <i>machine</i> — a VPS installs Min App Ver and restarts (add <i>force</i> in market hours / with LIVE legs)\n"
        "/rollback <i>machine</i> — a VPS goes back to the version before\n"
        "/restart <i>machine</i> — restart the app (add <i>force</i> with LIVE legs open)\n"
        "/help — this list\n"
        "A machine is named by a unique part of its portal name, e.g. <code>/status vps</code>. "
        "pause / resume / exitall ask first with a Yes button that only a linked portal admin can press.\n"
        "Tip: in a private chat with me, type / to pick a command from the menu.")
# ── TG_CHANNEL_20261215 ── Telegram's "/" menu (private chats and groups)
COMMANDS = [{"command": "status", "description": "every machine, or /status <machine>"},
            {"command": "pause", "description": "/pause <machine> - no new trades; open ones still exit"},
            {"command": "resume", "description": "/resume <machine> - new trades again"},
            {"command": "exitall", "description": "/exitall <machine> - KILL every LIVE strategy"},
            {"command": "update", "description": "/update <machine> - VPS: install Min App Ver"},   # ── REMOTE_UPDATE_20261216 ──
            {"command": "rollback", "description": "/rollback <machine> - VPS: previous version"},
            {"command": "restart", "description": "/restart <machine> - restart the app"},
            {"command": "link", "description": "/link CODE - link your portal admin (private chat only)"},
            {"command": "help", "description": "the command list"}]

SCHEMA = """
CREATE TABLE IF NOT EXISTS tg_links (tg_user_id TEXT PRIMARY KEY, username TEXT NOT NULL, tg_name TEXT,
  linked REAL NOT NULL);
CREATE TABLE IF NOT EXISTS tg_link_codes (code TEXT PRIMARY KEY, username TEXT NOT NULL, exp REAL NOT NULL);
"""

_pending: Dict[str, Dict[str, Any]] = {}
_lock = threading.Lock()
_me: Dict[str, Any] = {}
_started = [False]
_menu_set = [False]


def bot_name() -> str:
    return "@" + str(_me["username"]) if _me.get("username") else "the alerts bot"


def init() -> None:
    with store.conn() as c:
        c.executescript(SCHEMA)


# ── Telegram ─────────────────────────────────────────────────────────
def _api(token: str, method: str, params: Optional[dict] = None, timeout: float = 10) -> Tuple[bool, Any]:
    """(ok, result or description). Never raises; never logs the token."""
    try:
        body = json.dumps(params or {}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            js = json.loads(r.read().decode() or "{}")
    except Exception as e:
        try:
            js = json.loads(e.read().decode())   # an HTTPError carries Telegram's answer
        except Exception:
            return False, type(e).__name__
    return (True, js.get("result")) if js.get("ok") else (False, str(js.get("description") or "refused")[:200])


def _say(token: str, chat: str, text: str, reply_to: Optional[int] = None, buttons=None) -> Optional[int]:
    p: Dict[str, Any] = {"chat_id": chat, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True}
    if reply_to:
        p["reply_to_message_id"] = reply_to
        p["allow_sending_without_reply"] = True
    if buttons:
        p["reply_markup"] = {"inline_keyboard": buttons}
    ok, res = _api(token, "sendMessage", p)
    return int(res.get("message_id")) if ok and isinstance(res, dict) and res.get("message_id") else None


def _esc(s: Any) -> str:
    return str(s if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ── who may command ─────────────────────────────────────────────────
def new_link_code(username: str, now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    code = f"{secrets.randbelow(10**8):08d}"
    with store.conn() as c:
        c.execute("DELETE FROM tg_link_codes WHERE username=? OR exp<?", (username, now))
        c.execute("INSERT INTO tg_link_codes (code, username, exp) VALUES (?,?,?)", (code, username, now + CODE_TTL_S))
    return code


def links_for(username: str) -> List[Dict[str, Any]]:
    with store.conn() as c:
        return [dict(r) for r in c.execute("SELECT tg_user_id, tg_name, linked FROM tg_links WHERE username=?"
                                           " ORDER BY linked", (username,)).fetchall()]


def unlink(username: str, tg_user_id: str) -> bool:
    with store.conn() as c:
        return c.execute("DELETE FROM tg_links WHERE username=? AND tg_user_id=?",
                         (username, str(tg_user_id)[:20])).rowcount > 0


def _link(code: str, tg_user: Dict[str, Any], now: float) -> Optional[str]:
    code = re.sub(r"\D", "", code or "")
    if len(code) != 8:
        return None
    with store.conn() as c:
        r = c.execute("SELECT username FROM tg_link_codes WHERE code=? AND exp>=?", (code, now)).fetchone()
        if r is None:
            return None
        c.execute("DELETE FROM tg_link_codes WHERE code=?", (code,))
        name = " ".join(str(tg_user.get(k) or "") for k in ("first_name", "last_name")).strip() \
            or str(tg_user.get("username") or "")
        c.execute("INSERT INTO tg_links (tg_user_id, username, tg_name, linked) VALUES (?,?,?,?)"
                  " ON CONFLICT(tg_user_id) DO UPDATE SET username=excluded.username, tg_name=excluded.tg_name,"
                  " linked=excluded.linked", (str(tg_user["id"]), r["username"], name[:60], now))
    return r["username"]


def _cancel_code(text: str) -> bool:
    code = re.sub(r"\D", "", text or "")
    if len(code) != 8:
        return False
    with store.conn() as c:
        return c.execute("DELETE FROM tg_link_codes WHERE code=?", (code,)).rowcount > 0


def admin_for(tg_user_id: Any) -> Optional[str]:
    """The portal admin this Telegram account is linked to, while that admin is enabled."""
    with store.conn() as c:
        r = c.execute("SELECT username FROM tg_links WHERE tg_user_id=?", (str(tg_user_id),)).fetchone()
    if r is None:
        return None
    u = auth.get_user(r["username"])
    return u["username"] if u and not u["disabled"] and u["role"] == "admin" else None


# ── machines ─────────────────────────────────────────────────────────
def find_machine(word: str) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """(the one machine, []) or (None, the candidates)."""
    devs = [d for d in store.devices() if d.get("membership", "in") == "in" and d.get("last_seen")]
    w = " ".join(str(word or "").lower().replace("-", " ").replace("_", " ").split())
    if not w:
        return None, devs
    exact = [d for d in devs if str(d.get("label") or "").lower() == w or str(d["key"]).lower() == w]
    if len(exact) == 1:
        return exact[0], []
    parts = w.split()
    hits = [d for d in devs if all(p in str(d.get("label") or "").lower() for p in parts)]
    return (hits[0], []) if len(hits) == 1 else (None, hits or devs)


def _money(v: Any) -> str:
    try:
        x = float(v)
    except Exception:
        return "–"
    return ("−" if x < 0 else "") + f"₹{abs(x):,.0f}"


def _ago(ts: Any, now: float) -> str:
    try:
        s = now - float(ts)
    except Exception:
        return "never"
    return f"{int(s)}s ago" if s < 120 else f"{int(s // 60)} min ago" if s < 7200 else f"{int(s // 3600)} h ago"


def status_text(word: str, now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    snaps = store.snapshots()
    if not word:
        lines = ["<b>Fleet</b>"]
        for d in sorted(store.devices(), key=lambda d: str(d.get("label") or "").lower()):
            if d.get("membership", "in") != "in" or not d.get("last_seen"):
                continue
            s = (snaps.get(d["key"]) or {}).get("data") or {}
            rows = s.get("rows") or []
            t = s.get("totals") or {}
            live = [str(r.get("codename") or r.get("id")) for r in rows if r.get("mode") == "LIVE"]
            lines.append(f"• <b>{_esc(d.get('label'))}</b> · seen {_ago(d.get('last_seen'), now)} · "
                         f"{int(t.get('open_legs') or 0)} open legs · net today {_money(t.get('net', 0))}"
                         + (f" · LIVE: {_esc(', '.join(live))}" if live else ""))
        return "\n".join(lines) if len(lines) > 1 else "No machine in the fleet has reported yet."
    d, cands = find_machine(word)
    if d is None:
        return _which(word, cands)
    s = (snaps.get(d["key"]) or {}).get("data") or {}
    t = s.get("totals") or {}
    lines = [f"<b>{_esc(d.get('label'))}</b> · v{_esc(d.get('app_version'))} · seen {_ago(d.get('last_seen'), now)}"
             + (" · Kite logged in" if (s.get("broker") or {}).get("logged_in") else " · Kite NOT logged in"),
             f"Today: net {_money(t.get('net', 0))} (realised {_money(t.get('realised', 0))}, open "
             f"{_money(t.get('unrealised', 0))}) · {int(t.get('open_legs') or 0)} open legs"]
    for r in s.get("rows") or []:
        lines.append(f"• {_esc(r.get('codename') or r.get('id'))} ({_esc(r.get('id'))}) {_esc(r.get('mode'))} · "
                     f"{_esc(str(r.get('state') or '').lower())} · {int(r.get('open_legs') or 0)} open · "
                     f"net {_money(r.get('net', 0))}")
    if not s.get("rows"):
        lines.append("No strategy has traded today.")
    return "\n".join(lines)


def _which(word: str, cands: List[Dict[str, Any]]) -> str:
    names = ", ".join(_esc(c.get("label")) for c in cands[:12]) or "none"
    return (f"Which machine? “{_esc(word)}” matches {'several' if word else 'nothing given'}: {names}"
            if word and len(cands) > 1 else f"No machine matches “{_esc(word)}”. Machines: {names}")


# ── updates ──────────────────────────────────────────────────────────
def _targets(cfg: Dict[str, Any]) -> List[str]:
    return [str(t.get("chat_id")) for t in cfg.get("targets") or []]


def handle_update(u: Dict[str, Any], cfg: Dict[str, Any], now: Optional[float] = None,
                  spawn: Callable[..., Any] = None) -> Optional[str]:
    """One Telegram update. Returns what it did (tests read it). Never raises."""
    now = time.time() if now is None else now
    spawn = spawn or (lambda f, *a: threading.Thread(target=f, args=a, daemon=True).start())
    token = cfg.get("bot_token") or ""
    try:
        if isinstance(u.get("callback_query"), dict):
            return _on_button(u["callback_query"], token, now, spawn)
        m = next((u[k] for k in ("message", "channel_post") if isinstance(u.get(k), dict)), None)   # ── TG_CHANNEL_20261215 ──
        if not m or not isinstance(m.get("text"), str) or not m["text"].startswith("/"):
            return None
        chat = str((m.get("chat") or {}).get("id"))
        ctype = str((m.get("chat") or {}).get("type") or "")
        private, channel = ctype == "private", ctype == "channel"
        if not private and chat not in _targets(cfg):
            return "ignored: not an alert chat"
        if now - float(m.get("date") or 0) > MSG_MAX_AGE_S:
            return "ignored: old"
        words = m["text"].split()
        cmd, _, at = words[0][1:].partition("@")
        if at and _me.get("username") and at.lower() != str(_me["username"]).lower():
            return "ignored: another bot"
        cmd, arg = cmd.lower(), " ".join(words[1:])[:60]
        frm = m.get("from") or {}
        mid = m.get("message_id")
        if cmd == "link" and not private:   # ── TG_CHANNEL_20261215 ── a code others can see is cancelled
            gone = _cancel_code(arg)
            _say(token, chat, "✗ Never post a link code where others can see it"
                 + (" — I cancelled that one" if gone else "") + f". Get a new code on the portal and send "
                 f"<code>/link CODE</code> to me in a private chat: open {_esc(bot_name())} and press Start.", mid)
            return "refused: link outside a private chat"
        if cmd == "link":
            who = _link(arg, frm, now) if frm.get("id") else None
            _say(token, chat, f"✅ Linked to portal admin <b>{_esc(who)}</b>." if who else
                 "✗ That code is wrong or expired. Get a new one on the portal: any machine → Support → Actions.", mid)
            if who:
                store.audit(who, "telegram_link", f"{frm.get('id')} {frm.get('username') or ''}"[:120], "telegram")
            return f"link {'ok' if who else 'refused'}"
        if cmd not in ("status", "pause", "resume", "exitall", "help", "start", "update", "rollback", "restart"):   # ── REMOTE_UPDATE_20261216 ──
            return None
        who = None if channel else admin_for(frm.get("id"))   # a channel post has no sender: the Yes press is checked
        if not who and not channel:
            _say(token, chat, "✗ Not linked. A portal admin gets a code on any machine → Support → Actions "
                 f"(Telegram commands) and sends <code>/link CODE</code> to {_esc(bot_name())} in a private chat.", mid)
            return "refused: not linked"
        if cmd in ("help", "start"):
            _say(token, chat, HELP, mid)
            return "help"
        if cmd == "status":
            _say(token, chat, status_text(arg, now), mid)
            store.audit(who or "(channel)", "telegram_status", arg or "fleet", "telegram")
            return "status"
        force = False
        if cmd in ("update", "rollback", "restart") and arg.split() and arg.split()[-1].lower() in FORCE_WORDS:   # ── REMOTE_UPDATE_20261216 ──
            force, arg = True, " ".join(arg.split()[:-1])
        d, cands = find_machine(arg)
        if d is None:
            _say(token, chat, _which(arg, cands) + f"\nUsage: /{cmd} <i>machine</i>", mid)
            return "refused: machine"
        nonce = secrets.token_urlsafe(9)
        with _lock:
            for k in [k for k, p in _pending.items() if p["exp"] < now]:
                _pending.pop(k, None)
            _pending[nonce] = {"cmd": cmd, "key": d["key"], "label": d.get("label"),
                               "tg": str(frm.get("id")) if who else None,   # None: any linked admin may answer
                               "who": who, "chat": chat, "exp": now + CONFIRM_S, "mid": mid,
                               "force": force, "from_version": d.get("app_version")}   # ── REMOTE_UPDATE_20261216 ──
        warn = ("\nEvery LIVE strategy on it is KILLed: all its positions closed at market, GTTs cancelled, "
                "checked flat, then switched to PAPER." if cmd == "exitall" else
                "\nOpen trades keep their stops and still exit." if cmd == "pause" else "")
        if cmd in ("update", "rollback", "restart"):   # ── REMOTE_UPDATE_20261216 ──
            warn = (f"\nIt runs v{_esc(d.get('app_version') or '?')}. "
                    + ("It installs the version License Admin's Min App Ver names, then restarts (a few minutes). "
                       if cmd == "update" else "It goes back to the version it ran before, then restarts. "
                       if cmd == "rollback" else "The app and its strategies restart. ")
                    + ("<b>force</b>: also in market hours / with LIVE legs open." if force else
                       "Refused in market hours or with LIVE legs open (add <i>force</i> to override)."
                       if cmd != "restart" else "Refused with LIVE legs open (add <i>force</i> to override)."))
        _say(token, chat, f"{'🛑' if cmd == 'exitall' else '⏸' if cmd == 'pause' else '🔄' if cmd in ('update', 'rollback') else '🔁' if cmd == 'restart' else '▶️'} "
             + (f"<b>{_esc(who)}</b>: " if who else "") + f"{ACTIONS[cmd]} <b>{_esc(d.get('label'))}</b>?{warn}\n"
             + (f"Only you can answer, within {CONFIRM_S} s." if who else
                f"A linked portal admin answers, within {CONFIRM_S} s."), mid,
             buttons=[[{"text": "✅ Yes, " + ("exit all" if cmd == "exitall" else "roll back" if cmd == "rollback" else cmd),
                        "callback_data": f"tgc:{nonce}:y"},
                       {"text": "Cancel", "callback_data": f"tgc:{nonce}:n"}]])
        return f"asked {cmd}"
    except Exception as e:
        print(f"[TGCMD] update failed: {type(e).__name__}: {str(e)[:200]}")
        return "error"


def _on_button(q: Dict[str, Any], token: str, now: float, spawn) -> str:
    data = str(q.get("data") or "")
    qid = q.get("id")
    msg = q.get("message") or {}
    chat, mid = str((msg.get("chat") or {}).get("id")), msg.get("message_id")
    if not data.startswith("tgc:"):
        return "ignored: button"
    _, nonce, yn = (data.split(":") + ["", ""])[:3]
    presser = str((q.get("from") or {}).get("id"))
    with _lock:
        p = _pending.get(nonce)
        if p and p["tg"] and presser != p["tg"]:
            _api(token, "answerCallbackQuery", {"callback_query_id": qid, "text": f"Only {p['who']} can answer this."})
            return "refused: not the asker"
        if p and not p["tg"] and not admin_for(presser):   # ── TG_CHANNEL_20261215 ── posted in a channel
            _api(token, "answerCallbackQuery", {"callback_query_id": qid,
                                                "text": "Only a portal admin linked to Telegram can answer this."})
            return "refused: not linked"
        p = _pending.pop(nonce, None)
    if not p or p["exp"] < now:
        _api(token, "answerCallbackQuery", {"callback_query_id": qid, "text": "Expired — send the command again."})
        _api(token, "editMessageReplyMarkup", {"chat_id": chat, "message_id": mid, "reply_markup": {"inline_keyboard": []}})
        return "refused: expired"
    by = admin_for(presser)
    if not by or (p["who"] and by != p["who"]):
        _api(token, "answerCallbackQuery", {"callback_query_id": qid, "text": "Your link to the portal is gone."})
        return "refused: not linked"
    p["who"] = by
    _api(token, "answerCallbackQuery", {"callback_query_id": qid})
    if yn != "y":
        _api(token, "editMessageText", {"chat_id": chat, "message_id": mid, "parse_mode": "HTML",
                                         "text": f"Cancelled: {ACTIONS[p['cmd']]} <b>{_esc(p['label'])}</b>."})
        return "cancelled"
    kind, args = (("kill", {"confirm": True}) if p["cmd"] == "exitall" else
                  (p["cmd"], {"confirm": bool(p.get("force"))}) if p["cmd"] in ("update", "rollback", "restart") else   # ── REMOTE_UPDATE_20261216 ──
                  ("set", {"path": "global.trade_on", "value": p["cmd"] == "resume"}))
    row = support.create(p["key"], kind, args, p["who"], via="telegram", now=now)
    if kind == "kill":
        with store.conn() as c:
            c.execute("UPDATE support_requests SET exp=? WHERE id=?", (now + KILL_AGE_S, row["id"]))
    store.audit(p["who"], f"telegram_{p['cmd']}", f"{p['key']} {row['summary']} (via Telegram)", "telegram")
    _api(token, "editMessageText", {"chat_id": chat, "message_id": mid, "parse_mode": "HTML",
                                     "text": f"⏳ <b>{_esc(p['who'])}</b>: {ACTIONS[p['cmd']]} <b>{_esc(p['label'])}</b> "
                                             "— sent, waiting for the machine…"})
    spawn(_follow, token, chat, mid, p, row["id"])
    return f"sent {p['cmd']}"


def result_text(p: Dict[str, Any], r: Optional[Dict[str, Any]]) -> str:
    lab = _esc(p["label"])
    if r is None or r.get("status") == "expired" or not r.get("result"):
        return (f"⚠️ <b>{lab}</b> did not pick the request up in time (offline or asleep?). Nothing was done there. "
                + ("Exit in the app or the Kite app." if p["cmd"] == "exitall" else ""))
    res = r["result"]
    if not res.get("ok"):
        err = str(res.get("error") or "refused")
        if "unknown kind" in err and p["cmd"] == "exitall":
            err = "this machine's app is too old for /exitall (needs the release after v12.0.72)"
        if "unknown kind" in err and p["cmd"] in ("update", "rollback"):   # ── REMOTE_UPDATE_20261216 ──
            err = f"this machine's app is too old for /{p['cmd']} (needs the release after v12.0.78) — update it once by hand"
        tip = (f"\nSend <code>/{p['cmd']} {_esc(p['label'])} force</code> to do it anyway."
               if "confirm: true" in err and p["cmd"] in ("update", "rollback", "restart") else "")
        return f"✗ <b>{lab}</b> refused: {_esc(err[:300])}{tip}"
    d = res.get("data") or {}
    if p["cmd"] in ("update", "rollback"):   # ── REMOTE_UPDATE_20261216 ──
        return (f"🔄 <b>{lab}</b>: {'updating' if p['cmd'] == 'update' else 'rolling back'} v{_esc(d.get('from_version'))} → "
                f"<b>v{_esc(d.get('to_version'))}</b> ({int(d.get('open_live_legs') or 0)} LIVE legs open). "
                "I'll say when it is back.")
    if p["cmd"] == "restart":
        return f"🔁 <b>{lab}</b>: restarting ({int(d.get('open_live_legs') or 0)} LIVE legs open)."
    if p["cmd"] in ("pause", "resume"):
        return (f"{'⏸' if p['cmd'] == 'pause' else '▶️'} <b>{lab}</b>: Trading on {_esc(d.get('before'))} → "
                f"{_esc(d.get('after'))}. " + ("No new trades. Open trades keep their stops and still exit." if p["cmd"] == "pause"
                                                 else f"{_esc(d['note'])}." if d.get("note")   # ── ACCOUNT_GUARD_20261224 ──
                                                 else "New trades allowed again."))
    started = d.get("started") or []
    if not started:
        return f"✓ <b>{lab}</b>: nothing LIVE to exit" + (f" ({_esc(d.get('note'))})" if d.get("note") else "") + "."
    return (f"🛑 <b>{lab}</b>: KILL started for {_esc(', '.join(started))} "
            f"({int(d.get('open_live_legs') or 0)} LIVE legs open). I'll say when it reports flat.")


def _follow(token: str, chat: str, mid: Any, p: Dict[str, Any], rid: str,
            sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time) -> None:
    t0 = clock()
    r = None
    while clock() - t0 < WATCH_S:
        r = support.get(rid)
        if r and (r.get("result") or r.get("status") == "expired"):
            break
        sleep(2)
    _say(token, chat, result_text(p, r), mid)
    if p["cmd"] in ("update", "rollback") and r and (r.get("result") or {}).get("ok"):   # ── REMOTE_UPDATE_20261216 ──
        _watch_version(token, chat, mid, p, str(((r["result"].get("data") or {}).get("to_version")) or ""), sleep, clock)
        return
    if p["cmd"] != "exitall" or not r or not (r.get("result") or {}).get("ok") \
            or not ((r["result"].get("data") or {}).get("started")):
        return
    t1 = clock()
    legs = None
    while clock() - t1 < FLAT_WATCH_S:
        sleep(5)
        s = (store.snapshots().get(p["key"]) or {})
        if float(s.get("ts") or 0) > t1:
            legs = int(((s.get("data") or {}).get("totals") or {}).get("open_legs") or 0)
            if legs == 0:
                break
    _say(token, chat, f"✅ <b>{_esc(p['label'])}</b> reports flat: 0 open legs." if legs == 0 else
         f"⚠️ <b>{_esc(p['label'])}</b> still reports {legs if legs is not None else 'unknown'} open legs after "
         f"{FLAT_WATCH_S // 60} min — check the app and Kite now.", mid)


def _watch_version(token: str, chat: str, mid: Any, p: Dict[str, Any], want: str,
                   sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time) -> None:
    """── REMOTE_UPDATE_20261216 ── after /update or /rollback: wait for the machine to report the version it went to."""
    t0 = clock()
    ver = None
    while clock() - t0 < UPDATE_WATCH_S:
        sleep(10)
        d = store.device(p["key"]) or {}
        ver = d.get("app_version")
        if want and ver == want and float(d.get("last_seen") or 0) > t0:
            _say(token, chat, f"✅ <b>{_esc(p['label'])}</b> is back on <b>v{_esc(want)}</b>.", mid)
            return
    _say(token, chat, f"⚠️ <b>{_esc(p['label'])}</b> still reports v{_esc(ver or '?')} after {UPDATE_WATCH_S // 60} min "
         f"(wanted v{_esc(want)}). Check Support → Health on the portal (vps_update) or <code>scalp-update status</code>.", mid)


# ── the poller ───────────────────────────────────────────────────────
def _loop() -> None:
    offset: Optional[int] = None
    warned = ""
    while True:
        cfg = relay.config()
        token = cfg.get("bot_token") or ""
        if not token or not cfg.get("targets"):
            time.sleep(60)
            continue
        if not _me:
            ok, me = _api(token, "getMe")
            if ok and isinstance(me, dict):
                _me.update(me)
        if not _menu_set[0]:   # ── TG_CHANNEL_20261215 ── the "/" menu
            _menu_set[0], _ = _api(token, "setMyCommands", {"commands": COMMANDS})
        p: Dict[str, Any] = {"timeout": 25, "allowed_updates": ["message", "channel_post", "callback_query"]}
        if offset is not None:
            p["offset"] = offset
        ok, res = _api(token, "getUpdates", p, timeout=35)
        if not ok:
            if res != warned:
                print(f"[TGCMD] getUpdates refused: {res}")
                warned = res
            time.sleep(60 if ("webhook" in str(res).lower() or "conflict" in str(res).lower()) else 5)
            continue
        warned = ""
        for u in res or []:
            offset = int(u.get("update_id", 0)) + 1
            out = handle_update(u, cfg)
            if out and not out.startswith("ignored"):
                print(f"[TGCMD] {out}")


def start() -> None:
    if _started[0] or os.environ.get("MONSRV_NO_TGCMD") == "1" or os.environ.get("MONSRV_NO_WATCHER") == "1":
        return
    _started[0] = True
    threading.Thread(target=_loop, name="tg-commands", daemon=True).start()
