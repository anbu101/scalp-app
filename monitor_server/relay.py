"""
monitor_server/relay.py — ── FLEET_MONITOR_20261127 ── (TD-110)

Sends every new CRITICAL / ORDER_REJECTED / SYSTEM_ALERT from any install to
Telegram, so installs with no bot of their own (non-admin) still reach a
phone. Config (all optional; relay is off when no target resolves):

  secrets/monitor.json
    {"telegram_targets": [{"chat_id": "123"}, {"chat_id": "-100…"}],
     "bot_token": "…"}                 # optional: else the license server's
  /opt/scalp-license/secrets/telegram.json  {"bot_token", "chat_id"}
    → used for the bot token, and as the one default target when
      monitor.json lists none.

Which machines: ── FLEET_RELAY_PER_MACHINE_20261127 ── each machine has its own switch on its
Fleet card ("Send to <channel>", FLEET_SWITCH_LABEL_20261127: a PORTAL switch, not the app's Telegram setting) (admins change it; new machines start ON). Anbu
turns it off for his own Macs, which already page him. An old
"admin_devices" key in monitor.json is ignored.

Floods: at most PER_MIN messages per install per minute; the rest fold into
one "+N more" line. Backlog: an event older than STALE_S when it arrives
(an install catching up after being offline) is not sent one by one; the
install's backlog becomes one summary line. Never raises; sends on a
background thread with a short timeout.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import known_causes   # ── LOG_AGENT_20261215 ──
import debug_link     # ── DEBUG_LINK_20261215 ── (TD-238)

IST = ZoneInfo("Asia/Kolkata")

SECRETS_DIR = Path(os.environ.get("MONSRV_SECRETS_DIR", Path(__file__).resolve().parent / "secrets"))
LICENSE_TG = Path(os.environ.get("MONSRV_LICENSE_TELEGRAM", "/opt/scalp-license/secrets/telegram.json"))
PER_MIN = 6
STALE_S = 30 * 60
EMOJI = {"CRITICAL": "🚨", "ORDER_REJECTED": "🚫", "SYSTEM_ALERT": "⚠️"}

_q: "queue.Queue[tuple]" = queue.Queue(maxsize=2000)
_sent: Dict[str, List[float]] = {}
_folded: Dict[str, int] = {}
_started = [False]


def _read(p: Path) -> Dict[str, Any]:
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except Exception as e:
        print(f"[RELAY] {p} unreadable: {e}")
        return {}


def config() -> Dict[str, Any]:
    mon = _read(SECRETS_DIR / "monitor.json")
    lic = _read(LICENSE_TG)
    token = str(mon.get("bot_token") or lic.get("bot_token") or "").strip()
    targets = [t for t in (mon.get("telegram_targets") or []) if isinstance(t, dict) and t.get("chat_id")]
    if not targets and lic.get("chat_id"):
        targets = [{"chat_id": str(lic["chat_id"]), "admin_devices": False}]
    return {"bot_token": token, "targets": targets}


def _text(dev: Dict[str, Any], ev: Dict[str, Any]) -> str:
    d = ev.get("data") or {}
    label = escape(str(dev.get("label") or "install"))
    strat = escape(str(d.get("codename") or "")) if d.get("codename") else ""
    head = {"CRITICAL": "CRITICAL", "ORDER_REJECTED": "ORDER REJECTED",
            "SYSTEM_ALERT": escape(str(d.get("title") or "SYSTEM ALERT"))}.get(ev["kind"], ev["kind"])
    lines = [f"{EMOJI.get(ev['kind'], '⚠️')} <b>{head}</b> · {label}" + (f" · {strat}" if strat else "")]
    if d.get("symbol"):
        lines.append(f"Symbol: <code>{escape(str(d['symbol']))}</code>")
    lines.append(escape(str(d.get("message") or ""))[:900])
    dg = known_causes.diagnose(ev["kind"], d)   # ── LOG_AGENT_20261215 ── (TD-235 layer 1) likely cause + fix
    if dg:
        lines += [f"💡 <i>Likely cause:</i> {escape(dg['cause'])}", f"🔧 <i>Fix:</i> {escape(dg['fix'])}"]
    lines.append(datetime.fromtimestamp(float(ev.get("ts") or time.time()), IST).strftime("Time: %H:%M:%S IST"))
    return "\n".join(x for x in lines if x)


def plan(dev: Dict[str, Any], new_events: List[Dict[str, Any]], now: float) -> List[str]:
    """The messages to send for this batch (pure; tests call it)."""
    return [t for t, _ in plan_items(dev, new_events, now)]


def _debug(dev: Dict[str, Any], ev: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        return debug_link.markup(str(dev.get("label") or "install"), ev)
    except Exception as e:
        print(f"[RELAY] debug link skipped: {type(e).__name__}")
        return None


# ── DEBUG_LINK_20261215 ── (TD-238) each fresh alert carries its "Debug with Claude" button (Telegram reply_markup)
def plan_items(dev: Dict[str, Any], new_events: List[Dict[str, Any]], now: float) -> List[Tuple[str, Optional[dict]]]:
    """plan() with each message's reply_markup (None for the reconnect and "more alerts" notes)."""
    alerts = [e for e in new_events if e["kind"] in EMOJI]
    if not alerts:
        return []
    key = dev["key"]
    fresh = [e for e in alerts if now - float(e.get("ts") or now) <= STALE_S]
    stale = [e for e in alerts if e not in fresh]
    out: List[Tuple[str, Optional[dict]]] = []
    if stale:
        crit = sum(1 for e in stale if e["kind"] != "SYSTEM_ALERT")
        out.append((f"🕘 <b>{escape(str(dev.get('label') or 'install'))}</b> reconnected with "
                    f"{len(stale)} older alert(s) ({crit} critical) — see the Fleet Monitor portal", None))
    recent = [t for t in _sent.get(key, []) if t > now - 60]
    for e in fresh:
        if len(recent) < PER_MIN:
            out.append((_text(dev, e), _debug(dev, e)))
            recent.append(now)
        else:
            _folded[key] = _folded.get(key, 0) + 1
    if _folded.get(key) and len(recent) < PER_MIN:
        out.append((f"➕ {_folded.pop(key)} more alert(s) from <b>{escape(str(dev.get('label') or 'install'))}</b>"
                    " — see the Fleet Monitor portal", None))
        recent.append(now)
    _sent[key] = recent
    return out


def submit(dev: Dict[str, Any], new_events: List[Dict[str, Any]]) -> int:
    """Queue this batch's messages. Returns how many were queued."""
    try:
        # ── FLEET_RELAY_PER_MACHINE_20261127 ── (TD-117) the machine's own switch decides, for every target.
        # It replaced "skip ADMIN-licence installs": a friend can hold an ADMIN licence too.
        if int(dev.get("relay", 1) or 0) == 0:
            return 0
        cfg = config()
        if not cfg["bot_token"] or not cfg["targets"]:
            return 0
        msgs = plan_items(dev, new_events, time.time())
        n = 0
        for t in cfg["targets"]:
            for m, mk in msgs:
                try:
                    _q.put_nowait((cfg["bot_token"], str(t["chat_id"]), m) + ((mk,) if mk else ()))
                    n += 1
                except queue.Full:
                    print("[RELAY] queue full — message dropped")
        _ensure_worker()
        return n
    except Exception as e:
        print(f"[RELAY] submit failed: {e!r}")
        return 0


def target_label() -> str:
    """── FLEET_SWITCH_LABEL_20261127 ── what the per-machine switch sends to, in words for the Fleet card:
    the targets' "name"s from monitor.json ("Market Makers channel"), else "Telegram"."""
    try:
        names = [str(t.get("name") or "").strip() for t in config()["targets"]]
        names = [n for n in names if n]
        return ", ".join(names) if names else "Telegram"
    except Exception:
        return "Telegram"


def broadcast(text: str) -> int:
    """── FLEET_WATCH_20261127 ── (TD-112) one watcher notice (offline / back online / daily
    summary / reminder) to every target. The caller has already applied the
    machine's own Telegram switch. Returns how many were queued; never raises."""
    try:
        cfg = config()
        if not cfg["bot_token"] or not cfg["targets"]:
            return 0
        n = 0
        for t in cfg["targets"]:
            try:
                _q.put_nowait((cfg["bot_token"], str(t["chat_id"]), text))
                n += 1
            except queue.Full:
                print("[RELAY] queue full — notice dropped")
        _ensure_worker()
        return n
    except Exception as e:
        print(f"[RELAY] broadcast failed: {e!r}")
        return 0


def broadcast_to(targets: List[Dict[str, Any]], text: str) -> int:
    """── STOCK_SCREENER_20261231 ── (TD-434) one message to these chats instead of the fleet's own (screener.py). Never raises."""
    try:
        token, n = config()["bot_token"], 0
        for t in targets if token else []:
            try:
                _q.put_nowait((token, str(t["chat_id"]), text))
                n += 1
            except queue.Full:
                print("[RELAY] queue full — screener message dropped")
        _ensure_worker()
        return n
    except Exception as e:
        print(f"[RELAY] broadcast_to failed: {e!r}")
        return 0


def broadcast_silent(text: str) -> int:
    """# ── TRADES_CHANNEL_20261216 ── (TD-252) one fleet trade post (trade_relay.py) to every target, without a sound
    (Telegram disable_notification). The caller has already applied each machine's trades switch.
    Queue item: a dict. Returns how many were queued; never raises."""
    try:
        cfg = config()
        if not cfg["bot_token"] or not cfg["targets"]:
            return 0
        n = 0
        for t in cfg["targets"]:
            try:
                _q.put_nowait({"token": cfg["bot_token"], "chat_id": str(t["chat_id"]), "text": text})
                n += 1
            except queue.Full:
                print("[RELAY] queue full — trade post dropped")
        _ensure_worker()
        return n
    except Exception as e:
        print(f"[RELAY] broadcast_silent failed: {e!r}")
        return 0


def broadcast_photo(png: bytes, caption: str, fallback_text: str) -> int:
    """── FLEET_SUMMARY_CARD_20261127 ── (TD-126) the fleet summary card to every target:
    a photo with a short caption; if Telegram refuses the photo twice, that target gets
    fallback_text (the text summary) instead, so the summary is never lost.
    Queue items are (token, chat_id, fallback_text, png, caption). Never raises."""
    try:
        cfg = config()
        if not cfg["bot_token"] or not cfg["targets"]:
            return 0
        n = 0
        for t in cfg["targets"]:
            try:
                _q.put_nowait((cfg["bot_token"], str(t["chat_id"]), fallback_text, png, caption[:1024]))
                n += 1
            except queue.Full:
                print("[RELAY] queue full — summary card dropped")
        _ensure_worker()
        return n
    except Exception as e:
        print(f"[RELAY] broadcast_photo failed: {e!r}")
        return 0


def _multipart(fields: Dict[str, str], name: str, filename: str, blob: bytes, ctype: str):
    boundary = "----scalpfleet" + os.urandom(12).hex()
    out = bytearray()
    for k, v in fields.items():
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").encode()
    out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n").encode() + blob + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={boundary}"


def _send_photo(token: str, chat_id: str, png: bytes, caption: str) -> bool:
    try:
        body, ctype = _multipart({"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"},
                                 "photo", "fleet-summary.png", png, "image/png")
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto", data=body,
                                     headers={"Content-Type": ctype})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status == 200
    except Exception as e:
        print(f"[RELAY] photo send failed: {type(e).__name__}")
        return False


def _deliver(item: tuple) -> None:
    """One queued item: a text message, or a photo that falls back to its text."""
    if isinstance(item, dict):   # ── TRADES_CHANNEL_20261216 ── (TD-252) a silent trade post: one retry, no fallback
        if not _send(item["token"], item["chat_id"], item["text"], silent=True):
            time.sleep(2)
            _send(item["token"], item["chat_id"], item["text"], silent=True)
        return
    if len(item) == 5:
        token, chat_id, text, png, caption = item
        if _send_photo(token, chat_id, png, caption):
            return
        time.sleep(2)
        if _send_photo(token, chat_id, png, caption):
            return
        print("[RELAY] summary card refused twice — sending the text summary")
    elif len(item) == 4:   # ── DEBUG_LINK_20261215 ── a message with its Debug button: the alert must arrive even if the button is refused
        token, chat_id, text, mk = item
        if _send(token, chat_id, text, mk):
            return
        time.sleep(2)
        if _send(token, chat_id, text, mk):
            return
        print("[RELAY] message with its Debug button refused twice — sending it without the button")
        _send(token, chat_id, text)
        return
    else:
        token, chat_id, text = item
    if not _send(token, chat_id, text):
        time.sleep(2)
        _send(token, chat_id, text)


def _send(token: str, chat_id: str, text: str, markup: Optional[dict] = None, silent: bool = False) -> bool:
    try:
        form = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}
        if silent:   # ── TRADES_CHANNEL_20261216 ── (TD-252) trade posts never buzz a phone; alerts stay loud
            form["disable_notification"] = "true"
        if markup:   # ── DEBUG_LINK_20261215 ──
            form["reply_markup"] = json.dumps(markup, separators=(",", ":"))
        data = urllib.parse.urlencode(form).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status == 200
    except Exception as e:
        why = ""
        try:   # ── DEBUG_LINK_20261215 ── say what Telegram refused (its description; never the URL, which holds the bot token)
            why = " " + str(json.loads(e.read().decode()).get("description") or "")[:200] if hasattr(e, "read") else ""
        except Exception:
            pass
        print(f"[RELAY] send failed: {type(e).__name__}{why}")
        return False


def _worker() -> None:
    while True:
        _deliver(_q.get())   # ── FLEET_SUMMARY_CARD_20261127 ── text or photo
        time.sleep(0.05)


def _ensure_worker() -> None:
    if not _started[0]:
        _started[0] = True
        threading.Thread(target=_worker, name="relay", daemon=True).start()


def _reset_for_tests() -> None:
    _sent.clear()
    _folded.clear()
