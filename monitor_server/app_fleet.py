"""
monitor_server/app_fleet.py — ── FLEET_IN_APP_20261216 ── (TD-260)

The Fleet dashboard as data, for the Fleet page inside the Scalp app (admin licences only; the app decides that).
The app signs in with the same username + password + 6-digit code as the website (auth.login: same lockouts, a code
works once, same audit), keeps the session token on its own backend and sends it as "Authorization: Bearer …".

  POST /api/v1/app/login    {username, password, code} → {ok, token, username, role} · 401 on any failure
  GET  /api/v1/app/fleet    → facts() below · 401 without a live session
  POST /api/v1/app/logout   ends that session

facts() reads the same inputs as pages.fleet_page and uses its helpers (status, _machine_facts, booked_net,
out_of_date, _fleet_series), so the app and the website show the same numbers (TC-MONSRV-0150 compares them).
Plain values only: no HTML; the app escapes every text it shows.

── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) the website's other reading pages, as data, same inputs and filters:
  GET  /api/v1/app/machine/{key}            → machine()   (pages.machine_page)
  GET  /api/v1/app/alerts?device&unacked&days&strategy → alerts()  (pages.alerts_page)
  POST /api/v1/app/alerts/{id}/ack  {note}  → store.ack, the website's own (any signed-in user, as on the website)
  GET  /api/v1/app/trades?device…&strategy&from&to[&csv=1] → trades() (pages.trades_page) or the website's CSV
  GET  /api/v1/app/timeline?day&device      → timeline()  (pages.timeline_page)
Money goes out as the machine sent it, never rounded here: the app rounds to rupees exactly as pages.inr does, and
rounding to paise first could land on .50 and round the other way (DEF-192). Prices go out rounded to paise, which is
what pages.num prints (round() and the "{:.2f}" format pick the same digits).
"""

from __future__ import annotations

import json
import math
from typing import Any, Dict, Iterable, List, Optional

import debug_link     # ── FLEET_APP_VIEWS_20261216 ──
import known_causes   # ── FLEET_APP_VIEWS_20261216 ──
import pages


def bearer(headers) -> Optional[str]:
    """The session token from "Authorization: Bearer <token>", else None."""
    h = str(headers.get("authorization") or "")
    if not h.lower().startswith("bearer "):
        return None
    t = h[7:].strip()
    return t[:200] or None


def _points(points: Iterable[tuple]) -> List[List[float]]:
    return [[int(m), round(float(g), 2)] for m, g in points]


def _fleet_points(series: Dict[str, List[tuple]], keys: Iterable[str]) -> List[List[float]]:
    """pages._fleet_series with its minutes kept: [[minute of the IST day, fleet MTM], …]."""
    keys = [k for k in keys if series.get(k)]
    minutes = sorted({m for k in keys for m, _ in series[k]})
    vals = pages._fleet_series(series, keys)
    return [[int(m), round(float(v), 2)] for m, v in zip(minutes, vals)]


def _num(v: Any) -> Optional[float]:
    """A rupee amount as sent, unrounded (── FLEET_APP_VIEWS_20261216 ── DEF-192: was round(v, 2), and a value within
    half a paisa of .50 then rounded to the other rupee in the app); None when missing or not a finite number."""
    try:
        x = float(v)
    except Exception:
        return None
    return x if math.isfinite(x) else None


def _price(v: Any) -> Optional[float]:
    """── FLEET_APP_VIEWS_20261216 ── a price to paise, the digits pages.num prints."""
    x = _num(v)
    return None if x is None else round(x, 2)


def _kite(b: Any) -> Optional[Dict[str, Any]]:
    """pages.kite_chip as data: ok · off (logged in, trading off) · out (not logged in); None = no fresh answer."""
    if not isinstance(b, dict):
        return None
    state = "ok" if b.get("trade_ready") else "off" if b.get("logged_in") else "out"
    return {"state": state, "checked_at": b.get("checked_at")}


def facts(user: Dict[str, Any], devs, snaps, unacked, now: float, today: str, attention=(), series=None, feed=(),
          min_version: Optional[str] = None) -> Dict[str, Any]:
    series = series or {}
    labels = {d["key"]: d["label"] for d in devs}
    total_mtm = total_booked = total_risk = 0.0
    total_open = online = n_old = 0
    risk_known = False
    offline_names: List[str] = []
    items: List[Dict[str, Any]] = []
    mach: List[Dict[str, Any]] = []
    strat_machines: Dict[str, int] = {}
    strat_tot: Dict[str, float] = {}
    for d in devs:
        s = snaps.get(d["key"]) or {}
        data, is_today, tot, rows, broker = pages._machine_facts(d, s, today, now)
        st_cls, st_txt = pages.status(d, s, now)
        online += st_cls == "ok"
        old = pages.out_of_date(d.get("app_version"), min_version)
        n_old += old
        if st_cls in ("bad", "warn", "idle"):
            offline_names.append(d["label"])
        total_mtm += float(tot.get("gross") or 0)
        total_booked += pages.booked_net(tot) or 0.0 if tot else 0.0
        total_open += int(tot.get("open_legs") or 0)
        if tot.get("stops_known"):
            risk_known = True
            total_risk += float(tot.get("risk_to_stops") or 0)
        strats = []
        for r in rows:
            name = str(r.get("codename") or r.get("id") or "?")
            ol = int(r.get("open_legs") or 0)
            strats.append({"name": name, "mtm": _num(r.get("gross") or 0), "open_legs": ol,
                           "closed_trades": int(r.get("closed_trades") or 0),
                           "in_trade": bool(ol or r.get("state") == "OPEN")})
            strat_machines[name] = strat_machines.get(name, 0) + 1
            strat_tot[name] = strat_tot.get(name, 0.0) + float(r.get("gross") or 0)
        n_un = int(unacked.get(d["key"], 0))
        kite_bad = isinstance(broker, dict) and not broker.get("trade_ready")
        problem = st_cls in ("bad", "warn", "paused") or n_un > 0 or kite_bad or bool(data.get("error"))
        mach.append({
            "key": d["key"], "label": d["label"], "status": st_cls, "status_text": st_txt,
            "version": d.get("app_version"), "update_to": min_version if old else None,
            "last_seen": d.get("last_seen"), "updated_at": s.get("ts") if s else None,
            "kite": _kite(broker), "unacked": n_un, "relay": bool(d.get("relay", 1)),
            "has_numbers": bool(tot),
            "mtm": _num(tot.get("gross")) if tot else None,
            "booked": _num(pages.booked_net(tot)) if tot else None,
            "open_legs": int(tot.get("open_legs") or 0) if tot else 0,
            "closed_trades": int(tot.get("closed_trades") or 0) if tot else 0,
            "risk_to_stops": _num(tot.get("risk_to_stops")) if tot and tot.get("stops_known") else None,
            "series": _points(series.get(d["key"], [])),
            "strategies": strats, "problem": problem,
            "error": bool(data.get("error")) and is_today,
        })
        # Needs attention: machines (pages.fleet_page's wording)
        if st_cls in ("bad", "warn"):
            legs_txt = f' · {int(tot.get("open_legs") or 0)} open legs not being reported' if tot.get("open_legs") else ""
            items.append({"icon": "🔴", "kind": "OFFLINE" if st_cls == "bad" else "LATE", "key": d["key"], "machine": d["label"],
                          "text": f'{"offline" if st_cls == "bad" else "late"}: no check-in for '
                                  f'{pages.ago(d.get("last_seen"), now).replace(" ago", "")}{legs_txt}',
                          "ts": d.get("last_seen")})
        if kite_bad:
            what = "Kite trading is off" if broker.get("logged_in") else "Kite not logged in; it cannot take trades"
            items.append({"icon": "🔑", "kind": "KITE", "key": d["key"], "machine": d["label"], "text": what,
                          "ts": broker.get("checked_at")})
        if data.get("error") and is_today:
            items.append({"icon": "⚠️", "kind": "NUMBERS", "key": d["key"], "machine": d["label"],
                          "text": "the app could not build its numbers", "ts": s.get("ts")})
    mach.sort(key=lambda m: (not m["problem"], -float(m["mtm"] or 0), str(m["label"]).lower()))
    cols = sorted(strat_machines, key=lambda k: (-strat_machines[k], k.lower()))
    un_total = sum(unacked.values())
    attention = list(attention)
    alerts = [{"icon": pages.KIND_ICON.get(a["kind"], "🚨"), "kind": a["kind"], "alert_id": int(a["id"]),
               "key": a["device_key"], "machine": labels.get(a["device_key"], "?"), "codename": a.get("codename") or None,
               "text": str(a.get("summary") or ""), "ts": a["ts"]} for a in attention[:5]]
    feed_rows = [{"ts": r["ts"], "icon": pages._ev_icon(r), "kind": r.get("kind"), "key": r["device_key"],
                  "machine": labels.get(r["device_key"], str(r["device_key"])[:8]), "text": str(r.get("summary") or "")}
                 for r in feed]
    return {
        "ok": True,
        "user": {"username": user.get("username"), "role": user.get("role")},
        "now": now, "day": today, "min_version": min_version,
        "totals": {
            "mtm": _num(total_mtm), "booked": _num(total_booked), "open_legs": total_open,   # ── FLEET_APP_VIEWS_20261216 ── unrounded (DEF-192)
            "risk_to_stops": _num(total_risk) if risk_known and total_open else None,
            "online": online, "machines": len(devs), "out_of_date": n_old, "not_reporting": offline_names,
            "unacked": un_total, "oldest_unacked": min((a["ts"] for a in attention), default=None),
        },
        "fleet_series": _fleet_points(series, [d["key"] for d in devs]),
        "attention": alerts + items,
        "attention_more": max(un_total - min(len(attention), 5), 0),
        "machines": mach,
        "strategies": [{"name": c, "machines": strat_machines[c], "mtm": _num(strat_tot[c])} for c in cols],
        "feed": feed_rows,
    }


# ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) the website's other reading pages, as data ──────────────────────────
def _who(user: Dict[str, Any]) -> Dict[str, Any]:
    return {"username": user.get("username"), "role": user.get("role")}


def _machines(devs) -> List[Dict[str, Any]]:
    """The machine pickers: in the website's order (store.devices)."""
    return [{"key": d["key"], "label": d["label"]} for d in devs]


def _event(r: Dict[str, Any], labels: Dict[str, str]) -> Dict[str, Any]:
    return {"ts": r["ts"], "icon": pages._ev_icon(r), "kind": r.get("kind"), "key": r["device_key"],
            "machine": labels.get(r["device_key"], str(r["device_key"])[:8]), "text": str(r.get("summary") or "")}


def machine(user: Dict[str, Any], d: Dict[str, Any], s: Optional[Dict[str, Any]], now: float, today: str, channel: str,
            alerts, open_legs, events, series, min_version: Optional[str] = None, badge: int = 0) -> Dict[str, Any]:
    """pages.machine_page as data: the header, the five numbers, the notes, strategies today, open positions, today's
    events. Same helpers, so the same numbers (TC-MONSRV-0156)."""
    s = s or {}
    data, is_today, tot, rows, broker = pages._machine_facts(d, s, today, now)
    st_cls, st_txt = pages.status(d, s, now)
    old = pages.out_of_date(d.get("app_version"), min_version)
    notes = []
    if data.get("error"):
        notes.append(f"The app could not build its numbers: {data['error']}")
    if tot.get("approx") or tot.get("marks_stale"):
        notes.append("Some marks are approximate or stale.")
    if d.get("dropped"):
        notes.append(f"{d['dropped']} events were dropped on the machine (outbox full).")
    return {
        "ok": True, "user": _who(user), "now": now, "day": today, "badge": badge,
        "machine": {
            "key": d["key"], "label": d["label"], "status": st_cls, "status_text": st_txt,
            "version": d.get("app_version"), "update_to": min_version if old else None, "tier": d.get("tier") or "",
            "relay": bool(d.get("relay", 1)), "channel": channel, "last_seen": d.get("last_seen"),
            "updated_at": s.get("ts") if s else None, "kite": _kite(broker),
            "unacked": sum(1 for a in alerts if not a.get("ack_user") and a["kind"] in ("CRITICAL", "ORDER_REJECTED")),
        },
        "has_numbers": bool(tot),
        "totals": {
            "mtm": _num(tot.get("gross")), "booked": _num(pages.booked_net(tot)) if tot else None,
            "realised": _num(tot.get("realised")), "unrealised": _num(tot.get("unrealised")),
            "charges": _num(tot.get("charges")) if tot.get("charges") else None,
            "open_legs": int(tot.get("open_legs") or 0), "closed_trades": int(tot.get("closed_trades") or 0),
            "risk_to_stops": _num(tot.get("risk_to_stops")) if tot.get("stops_known") else None,
        },
        "notes": notes,
        "strategies": [{"name": str(r.get("codename") or r.get("id") or "?"), "state": r.get("state"),
                        "open_legs": int(r.get("open_legs") or 0), "closed_trades": int(r.get("closed_trades") or 0),
                        "realised": _num(r.get("realised")),
                        "unrealised": _num(r.get("unrealised")) if r.get("open_legs") else None,
                        "mtm": _num(r.get("gross"))} for r in rows],
        "positions": [{"symbol": lg["data"].get("symbol"), "side": "SELL" if lg["data"].get("short") else "BUY",
                       "qty": lg["data"].get("qty"), "entry": _price(lg["data"].get("entry")),
                       "strategy": lg.get("strategy_id"), "entry_ts": lg["data"].get("entry_ts")} for lg in open_legs],
        "series": _points(series or []),
        "feed": [_event(r, {d["key"]: d["label"]}) for r in events],
    }


def _alert(user: Dict[str, Any], labels: Dict[str, str], r: Dict[str, Any]) -> Dict[str, Any]:
    """One row of pages.alerts_page, with pages._alert_extra's likely cause / fix and (admins) Debug with Claude."""
    try:
        data = json.loads(r["data"]) if isinstance(r.get("data"), str) else (r.get("data") or {})
    except Exception:
        data = {}
    try:
        dg = known_causes.diagnose(r["kind"], data if isinstance(data, dict) else {})
    except Exception:
        dg = None
    try:
        dbg = debug_link.url(labels.get(r["device_key"], "a machine"), r) if user.get("role") == "admin" else None
    except Exception:
        dbg = None
    acked = bool(r.get("ack_user"))
    return {"id": int(r["id"]), "ts": r["ts"], "key": r["device_key"],
            "machine": labels.get(r["device_key"], str(r["device_key"])[:8]), "kind": r["kind"],
            "codename": r.get("codename") or None, "text": str(r.get("summary") or ""),
            "ack": {"user": r["ack_user"], "ts": r.get("ack_ts"), "note": r.get("ack_note") or ""} if acked else None,
            "can_ack": not acked and r["kind"] != "SYSTEM_ALERT",
            "cause": (dg or {}).get("cause"), "fix": (dg or {}).get("fix"), "debug_url": dbg}


def alerts(user: Dict[str, Any], devs, rows, device: str, unacked_only: bool, days: int, strategy: str, names,
           now: float, badge: int = 0) -> Dict[str, Any]:
    labels = {d["key"]: d["label"] for d in devs}
    return {"ok": True, "user": _who(user), "now": now, "badge": badge,
            "filters": {"device": device, "unacked": bool(unacked_only), "days": days, "strategy": strategy},
            "machines": _machines(devs), "strategies": list(names), "alerts": [_alert(user, labels, r) for r in rows]}


def trades(user: Dict[str, Any], devs, legs, f: Dict[str, Any], now: float, badge: int = 0) -> Dict[str, Any]:
    """pages.trades_page as data: the three numbers and one row per leg, oldest first."""
    labels = {d["key"]: d["label"] for d in devs}
    rows, net, n_open = [], 0.0, 0
    for r in legs:
        x = r["data"]
        is_open = bool(x.get("open"))
        n_open += is_open
        net += float(x.get("net") or 0) if not is_open else 0
        rows.append({"day": r.get("day"), "entry_ts": x.get("entry_ts"), "exit_ts": x.get("exit_ts"),
                     "key": r["device_key"], "machine": labels.get(r["device_key"], str(r["device_key"])[:8]),
                     "strategy": r.get("strategy_id"), "symbol": x.get("symbol"), "side": "SELL" if x.get("short") else "BUY",
                     "qty": x.get("qty"), "entry": _price(x.get("entry")),
                     "exit": _price(x.get("exit")) if x.get("exit") is not None else None,
                     "net": None if is_open else _num(x.get("net")), "open": is_open, "reason": str(x.get("reason") or "")})
    return {"ok": True, "user": _who(user), "now": now, "badge": badge,
            "filters": {"device": list(f["device"]), "strategy": f["strategy"], "from": f["from"], "to": f["to"]},
            "machines": _machines(devs), "totals": {"legs": len(legs), "open": n_open, "net": _num(net)}, "legs": rows}


def timeline(user: Dict[str, Any], devs, rows, day: str, device: str, today: str, now: float,
             badge: int = 0) -> Dict[str, Any]:
    labels = {d["key"]: d["label"] for d in devs}
    return {"ok": True, "user": _who(user), "now": now, "badge": badge, "day": day, "today": today,
            "live": day == today, "filters": {"day": day, "device": device}, "machines": _machines(devs),
            "events": [dict(_event(r, labels), received_at=r.get("received_at")) for r in rows]}
