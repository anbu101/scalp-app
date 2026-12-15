"""── DEBUG_LINK_20261215 ── (TD-238) "Debug with Claude" under each relayed alert.

A link (a button under the alert on Telegram, and next to the alert on the portal's Alerts page) that opens a
NEW Claude Code session — in the Claude app on a phone, in the browser elsewhere — on the GitHub repository,
with a short prompt filled in but not sent. You read it and press send only when the alert needs more digging.
The session runs in Anthropic's cloud on a copy of the repository (not on a Mac); it reaches the machine
through the support door with a READ-ONLY support token kept in its cloud environment (docs/DEBUG_WITH_CLAUDE.md).

The link names the machine by its portal label, never its licence key, and carries only the alert id: the
session runs `./scalp-support alert <id>` for the rest (alert_detail below). Token-shaped values in the alert
message are hidden before it goes into the link.

Link format (documented by Anthropic, "Start a session from a link"):
  https://claude.ai/code/new?repo=<owner/name>&q=<prompt>
MONSRV_DEBUG_LINK=0 turns the link off; MONSRV_DEBUG_REPO picks the repository (default anbu101/scalp-app).
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import known_causes
import store

IST = timezone(timedelta(hours=5, minutes=30))
NEW_URL = "https://claude.ai/code/new"
MAX_URL = 1800           # whole link; a Telegram button URL stays well inside what Telegram takes
BUTTON_TEXT = "🛠 Debug with Claude"
KIND_WORD = {"CRITICAL": "CRITICAL alert", "ORDER_REJECTED": "order rejection", "SYSTEM_ALERT": "system alert"}

_SECRETS = [
    (re.compile(r"(?<!\d)\d{6,12}:[A-Za-z0-9_-]{30,}"), "<hidden>"),                       # Telegram bot token
    (re.compile(r"\bSCLP(?:-[A-Z0-9]{4}){3,4}\b"), "<licence>"),                            # licence key
    (re.compile(r"\bsst_[A-Za-z0-9_-]{10,}"), "<hidden>"),                                   # support token
    (re.compile(r"\b[0-9a-fA-F]{32,}\b"), "<hidden>"),                                       # long hex (secrets, hashes)
    (re.compile(r"(?i)\b(access_token|request_token|api_key|api_secret|password|passwd|totp|secret|authorization)"
                r"(\s*[=:]\s*)(\S+)"), r"\1\2<hidden>"),
]


def repo() -> str:
    return (os.environ.get("MONSRV_DEBUG_REPO") or "anbu101/scalp-app").strip()


def enabled() -> bool:
    return (os.environ.get("MONSRV_DEBUG_LINK", "1").strip() != "0"
            and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo()) is not None)


def scrub(text: str) -> str:
    t = str(text or "")
    for rx, rep in _SECRETS:
        t = rx.sub(rep, t)
    return t


def _data(ev: Dict[str, Any]) -> Dict[str, Any]:
    d = ev.get("data")
    if isinstance(d, str):
        try:
            d = json.loads(d)
        except Exception:
            d = {}
    return d if isinstance(d, dict) else {}


def prompt(label: str, ev: Dict[str, Any], msg_cap: int = 300, with_cause: bool = True) -> str:
    """The text filled into the new session (pure; tests call it)."""
    d = _data(ev)
    kind = str(ev.get("kind") or "")
    when = datetime.fromtimestamp(float(ev.get("ts") or 0), IST)
    strat = str(d.get("codename") or d.get("strategy_id") or ev.get("codename") or "").strip()
    msg = " ".join(scrub(d.get("message") or d.get("title") or ev.get("summary") or "").split())
    if len(msg) > msg_cap:
        msg = msg[:msg_cap].rstrip() + "…"
    head = (f"Debug Fleet Monitor alert #{int(ev.get('id') or 0)}: {KIND_WORD.get(kind, kind)} on "
            f"\"{' '.join(str(label or 'a machine').split())[:60]}\"" + (f", strategy {strat[:40]}" if strat else "")
            + f", {when:%d %b %Y %H:%M:%S} IST.")
    lines = [head, f"Message: \"{msg}\""]
    dg = known_causes.diagnose(kind, d) if with_cause else None
    if dg:
        lines.append(f"Known-cause rule {dg['id']} says: {dg['cause']}")
    lines += [
        "",
        f"1. Run `./scalp-support alert {int(ev.get('id') or 0)}` (full alert, machine key, log window, nearby events).",
        "2. Read that machine's log around it (`./scalp-support logs <key> --day <day> --from HH:MM --to HH:MM`), "
        "its health, and the strategy's settings.",
        "3. Read CLAUDE.md and REPO_MAP.md, find the cause in the code, and tell me whether it is the machine, "
        "the broker or our code, with the log lines that show it.",
        "4. If our code needs a fix, write it the CLAUDE.md way (one apply script, with a test) on a new branch.",
        "Read only: never change settings or restart the machine; tell me what to do instead.",
    ]
    return "\n".join(lines)


def url(label: str, ev: Dict[str, Any]) -> Optional[str]:
    """The link, or None when it is off or the alert has no id. Shortens the message to fit MAX_URL."""
    if not enabled() or not ev.get("id"):
        return None
    for cap, cause in ((300, True), (160, True), (80, False), (0, False)):
        q = urllib.parse.urlencode({"repo": repo(), "q": prompt(label, ev, cap, cause)}, quote_via=urllib.parse.quote)
        u = f"{NEW_URL}?{q}"
        if len(u) <= MAX_URL:
            return u
    return None


def markup(label: str, ev: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Telegram reply_markup with the one button, or None."""
    u = url(label, ev)
    return {"inline_keyboard": [[{"text": BUTTON_TEXT, "url": u}]]} if u else None


def alert_detail(event_id: int) -> Optional[Dict[str, Any]]:
    """What `scalp-support alert <id>` shows: the alert, its machine, the likely cause, the log window and
    the machine's other events from 60 minutes before to 30 after."""
    with store.conn() as c:
        r = c.execute("SELECT e.*, a.username AS ack_user, a.ts AS ack_ts, a.note AS ack_note FROM events e"
                      " LEFT JOIN acks a ON a.event_id=e.id WHERE e.id=?", (int(event_id),)).fetchone()
        if r is None:
            return None
        ev = dict(r)
        dev = c.execute("SELECT key, label, app_version, last_seen, membership FROM devices WHERE key=?",
                        (ev["device_key"],)).fetchone()
        near = c.execute("SELECT id, ts, kind, codename, summary FROM events WHERE device_key=? AND ts BETWEEN ? AND ?"
                         " AND id<>? ORDER BY ts LIMIT 40",
                         (ev["device_key"], float(ev["ts"]) - 3600, float(ev["ts"]) + 1800, ev["id"])).fetchall()
    d = _data(ev)
    t = datetime.fromtimestamp(float(ev["ts"]), IST)
    hm = lambda x: x.strftime("%H:%M")   # noqa: E731
    return {
        "ok": True, "id": ev["id"], "kind": ev["kind"], "time_ist": t.strftime("%Y-%m-%d %H:%M:%S"),
        "machine": ({"key": dev["key"], "label": dev["label"], "app_version": dev["app_version"],
                     "membership": dev["membership"],
                     "last_seen_ist": datetime.fromtimestamp(float(dev["last_seen"]), IST).strftime("%Y-%m-%d %H:%M:%S")
                     if dev["last_seen"] else None} if dev else {"key": ev["device_key"]}),
        "strategy": ev.get("strategy_id"), "codename": ev.get("codename"), "summary": ev.get("summary"),
        "data": d, "likely": known_causes.diagnose(ev["kind"], d),
        "acknowledged": ({"by": ev["ack_user"], "note": ev["ack_note"],
                          "at_ist": datetime.fromtimestamp(float(ev["ack_ts"]), IST).strftime("%Y-%m-%d %H:%M:%S")}
                         if ev.get("ack_user") else None),
        "log_window": {"day": t.strftime("%Y-%m-%d"), "from": hm(t - timedelta(minutes=10)),
                       "to": hm(t + timedelta(minutes=10))},
        "nearby": [{"id": n["id"], "time_ist": datetime.fromtimestamp(float(n["ts"]), IST).strftime("%H:%M:%S"),
                    "kind": n["kind"], "codename": n["codename"], "summary": n["summary"]} for n in near],
    }
