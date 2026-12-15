"""
monitor_server/health.py — ── LOG_AGENT_20261215 ── (TD-235, layer 2 base)

The nightly health check of every machine, done by a scheduled Claude task on
Anbu's own Claude plan (no API cost; decided 15 Dec 2026). This droplet only
prepares and keeps:

  digest(day)   one compact bundle per machine for Claude to read: label, version,
                last seen, the day's alerts with the known-cause diagnosis
                (known_causes.py), and the day's error lines from the VPS day log
                the licence server keeps (vps_logs, 14 days): each distinct line once,
                with how often and first/last time, and the two lines before its first
                time. Desktop machines send no day log: Claude reads theirs through the
                support door (scalp-support logs <machine> --errors).
  save_report   the report Claude writes: a summary and, per machine, ok / attention
                and a short text. Kept here (the portal's Health page) and sent to the
                Telegram targets (the admins' group).

Nothing here changes a machine. A suggested fix is applied by an admin through
the support door, which records it on the audit trail.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import known_causes
import store
from store import IST

VPS_LOGS = Path(os.environ.get("MONSRV_VPS_LOGS", "/opt/scalp-license/data/vps_logs"))
ERROR_RE = re.compile(r"ERROR|CRITICAL|Traceback|Exception|\[ERR|REJECTED|FAILED", re.I)
NOISE_RE = re.compile(r"reject=|rejection=|\[HA\]\[REJECT\]")      # signal filters, not faults
MAX_DISTINCT = 30            # distinct error lines per machine in the digest
MAX_LINE = 300
MAX_RAW_READ = 200 * 1024 * 1024
KEEP_REPORT_DAYS = 120
TG_MAX = 3800                # Telegram allows 4096 characters

SCHEMA = """
CREATE TABLE IF NOT EXISTS health_reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, created REAL NOT NULL, author TEXT NOT NULL,
  summary TEXT NOT NULL, machines TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS health_reports_day ON health_reports (day);
"""


def init() -> None:
    with store.conn() as c:
        c.executescript(SCHEMA)


def _slot(key: str) -> str:
    return hashlib.sha256(key.strip().upper().encode()).hexdigest()[:16]


def _norm(line: str) -> str:
    return re.sub(r"\d+(\.\d+)?", "#", line)[:160]


def log_errors(key: str, day: str) -> Optional[Dict[str, Any]]:
    """The day's error lines from the VPS day log kept on this droplet, or None when there is none."""
    p = VPS_LOGS / _slot(key) / f"{day}.log.gz"
    if not p.is_file():
        return None
    seen: Dict[str, Dict[str, Any]] = {}
    prev: List[str] = []
    total = read = 0
    try:
        with gzip.open(p, "rt", encoding="utf-8", errors="replace") as f:
            for line in f:
                read += len(line)
                if read > MAX_RAW_READ:
                    break
                line = line.rstrip("\n")
                total += 1
                if ERROR_RE.search(line) and not NOISE_RE.search(line):
                    k = _norm(line[11:] if line[:1] == "[" else line)
                    t = line[1:9] if line[:1] == "[" else ""
                    s = seen.get(k)
                    if s:
                        s["count"] += 1
                        s["last"] = t
                    elif len(seen) < MAX_DISTINCT:
                        seen[k] = {"line": line[:MAX_LINE], "count": 1, "first": t, "last": t,
                                   "before": [x[:MAX_LINE] for x in prev[-2:]]}
                    else:
                        seen.setdefault("__more__", {"line": "(more distinct errors not listed)", "count": 0})
                        seen["__more__"]["count"] += 1
                prev.append(line)
                if len(prev) > 2:
                    prev.pop(0)
    except Exception as e:
        return {"file": p.name, "unreadable": f"{type(e).__name__}"}
    rows = sorted(seen.values(), key=lambda r: -r["count"])
    return {"file": p.name, "lines": total, "error_lines": sum(r["count"] for r in rows), "distinct": rows}


def digest(day: str, now: Optional[float] = None) -> Dict[str, Any]:
    now = time.time() if now is None else now
    out = []
    for d in store.devices():
        if not d.get("last_seen") or now - float(d["last_seen"]) > 7 * 86400:
            continue
        alerts = []
        for ev in reversed(store.events(day, d["key"], store.ALERT_KINDS, limit=300)):
            try:
                data = json.loads(ev.get("data") or "{}")
            except Exception:
                data = {}
            alerts.append({"time": datetime.fromtimestamp(float(ev["ts"]), IST).strftime("%H:%M:%S"),
                           "kind": ev["kind"], "strategy": ev.get("codename") or ev.get("strategy_id") or "",
                           "title": str(data.get("title") or "")[:120],
                           "message": str(data.get("message") or ev.get("summary") or "")[:600],
                           "diagnosis": known_causes.diagnose(ev["kind"], data)})
        logs = log_errors(d["key"], day)
        out.append({"key": d["key"], "label": d.get("label") or d["key"][:8], "app_version": d.get("app_version"),
                    "last_seen": datetime.fromtimestamp(float(d["last_seen"]), IST).strftime("%Y-%m-%d %H:%M"),
                    "support_on": int(d.get("support_on", 1) or 0), "alerts": alerts,
                    "day_log": logs if logs is not None else
                    {"none": "no day log on the droplet (a desktop, or a VPS before the release that sends it): "
                             "read it with scalp-support logs <machine> --day " + day + " --errors"}})
    return {"day": day, "made_at": datetime.fromtimestamp(now, IST).strftime("%Y-%m-%d %H:%M IST"), "machines": out}


def _clean(s: Any, n: int) -> str:
    return re.sub(r"[\x00-\x08\x0b-\x1f]", "", str(s or "")).strip()[:n]


def save_report(day: str, author: str, body: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
    """Keep a report. body = {summary, machines: [{key, status: ok|attention, text}]}. Raises ValueError."""
    now = time.time() if now is None else now
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", day or ""):
        raise ValueError("day must be YYYY-MM-DD")
    summary = _clean(body.get("summary"), 2000)
    if not summary:
        raise ValueError("summary is required")
    known = {d["key"]: d.get("label") or d["key"][:8] for d in store.devices()}
    machines = []
    for m in (body.get("machines") or [])[:200]:
        if not isinstance(m, dict):
            continue
        key = _clean(m.get("key"), 64).upper()
        status = m.get("status") if m.get("status") in ("ok", "attention") else None
        if key not in known or not status:
            raise ValueError(f"each machine needs a fleet key and status ok|attention (got {key or '?'})")
        machines.append({"key": key, "label": known[key], "status": status, "text": _clean(m.get("text"), 1500)})
    with store.conn() as c:
        cur = c.execute("INSERT INTO health_reports (day, created, author, summary, machines) VALUES (?,?,?,?,?)",
                        (day, now, author[:64], summary, json.dumps(machines)))
        rid = cur.lastrowid
        c.execute("DELETE FROM health_reports WHERE created < ?", (now - KEEP_REPORT_DAYS * 86400,))
    return {"id": rid, "day": day, "summary": summary, "machines": machines}


def reports(limit: int = 30) -> List[Dict[str, Any]]:
    rows = store._rows("SELECT * FROM health_reports ORDER BY created DESC LIMIT ?", (int(limit),))
    for r in rows:
        try:
            r["machines"] = json.loads(r["machines"])
        except Exception:
            r["machines"] = []
    return rows


def telegram_text(rep: Dict[str, Any]) -> str:
    from html import escape
    att = [m for m in rep["machines"] if m["status"] == "attention"]
    head = (f"🩺 <b>Nightly health · {escape(rep['day'])}</b>\n"
            f"{len(rep['machines']) - len(att)} ok, {len(att)} need attention\n\n{escape(rep['summary'])}")
    parts = [head] + [f"\n\n⚠️ <b>{escape(m['label'])}</b>\n{escape(m['text'])}" for m in att]
    text = ""
    for p in parts:
        if len(text) + len(p) > TG_MAX:
            text += "\n\n… more on the portal's Health page"
            break
        text += p
    return text
