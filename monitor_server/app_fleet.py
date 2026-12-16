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
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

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
    try:
        return round(float(v), 2)
    except Exception:
        return None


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
            "mtm": round(total_mtm, 2), "booked": round(total_booked, 2), "open_legs": total_open,
            "risk_to_stops": round(total_risk, 2) if risk_known and total_open else None,
            "online": online, "machines": len(devs), "out_of_date": n_old, "not_reporting": offline_names,
            "unacked": un_total, "oldest_unacked": min((a["ts"] for a in attention), default=None),
        },
        "fleet_series": _fleet_points(series, [d["key"] for d in devs]),
        "attention": alerts + items,
        "attention_more": max(un_total - min(len(attention), 5), 0),
        "machines": mach,
        "strategies": [{"name": c, "machines": strat_machines[c], "mtm": round(strat_tot[c], 2)} for c in cols],
        "feed": feed_rows,
    }
