"""
monitor_server/app_fleet.py — ── FLEET_IN_APP_20261216 ── (TD-260)

The Fleet dashboard as data, for the Fleet page inside the Scalp app (admin licences only; the app decides that).
The app signs in with the same username + password + 6-digit code as the website (auth.login: same lockouts, a code
works once, same audit), keeps the session token on its own backend and sends it as "Authorization: Bearer …".

  POST /api/v1/app/login    {username, password, code} → {ok, token, username, role} · 401 on any failure
  GET  /api/v1/app/fleet    → facts() below · 401 without a live session
  POST /api/v1/app/logout   ends that session
  GET  /api/v1/widget       → widget(facts()) for the iPhone widget, by its own key   ── FLEET_WIDGET_20261223 ──

facts() reads the same inputs as pages.fleet_page and uses its helpers (status, _machine_facts, booked_net,
out_of_date, _fleet_series), so the app and the website show the same numbers (TC-MONSRV-0150 compares them).
Plain values only: no HTML; the app escapes every text it shows.
── FLEET_HERO_20261218 ── (TD-294) totals.realised / totals.unrealised: the fleet's closed and open P&L, for the
"Closed / Open" line under the app's big number. Sent only when the two add up to totals.mtm (every machine sent
both); otherwise None, and the app leaves that line out rather than show parts that do not make the whole.

── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) the website's other reading pages, as data, same inputs and filters:
  GET  /api/v1/app/machine/{key}            → machine()   (pages.machine_page)
  GET  /api/v1/app/alerts?device&unacked&days&strategy → alerts()  (pages.alerts_page)
  POST /api/v1/app/alerts/{id}/ack  {note}  → store.ack, the website's own (any signed-in user, as on the website)
  GET  /api/v1/app/trades?device…&strategy&from&to[&csv=1] → trades() (pages.trades_page) or the website's CSV
  GET  /api/v1/app/timeline?day&device      → timeline()  (pages.timeline_page)
── FLEET_APP_DAY_20261216 ── (TD-263 part 2) the Day summary and Health:
  GET  /api/v1/app/day?day|from&to&device…&view → day() for one day (pages.day_page), day_range() for a period
                                            (pages.day_range_page + day_analytics: Summary and the seven analytics tabs)
  GET  /api/v1/app/health                   → health()    (pages.health_page: the nightly reports)
── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) Support:
  GET  /api/v1/app/support                  → support_home()  (pages.support_home: every machine, its last request)
  GET  /api/v1/app/support/{key}?tab&s&opened → support()     (pages.support_page: Health · Logs · Settings · Actions · Audit)
  POST /api/v1/app/support/{key}/ask        a request (the website's form fields); a change (set, restart, update,
                                            roll-back) also needs a fresh 6-digit code (auth.fresh_code)
  POST /api/v1/app/support/{key}/save       Save on a strategy's settings: the website's Save, plus a fresh code
Percentages, ratios and hold times go out as the website prints them (rounded the same way: round(v, 1), round(v, 2),
whole minutes), so the app only lays them out; money stays unrounded, as above.
Money goes out as the machine sent it, never rounded here: the app rounds to rupees exactly as pages.inr does, and
rounding to paise first could land on .50 and round the other way (DEF-192). Prices go out rounded to paise, which is
what pages.num prints (round() and the "{:.2f}" format pick the same digits).
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta   # ── FLEET_APP_DAY_20261216 ──
from typing import Any, Dict, Iterable, List, Optional

import debug_link     # ── FLEET_APP_VIEWS_20261216 ──
import known_causes   # ── FLEET_APP_VIEWS_20261216 ──
import day_analytics   # ── FLEET_APP_DAY_20261216 ──
import pages
import strategies   # ── UI_FLEET_20261225 ── (TD-358, finding 25) code names
import support_schema   # ── FLEET_APP_SUPPORT_20261216 ──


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
          min_version: Optional[str] = None,
          legs=None) -> Dict[str, Any]:   # ── FLEET_STRAT_DETAIL_20261221 ── today's legs by machine (store.fleet_legs)
    series = series or {}
    labels = {d["key"]: d["label"] for d in devs}
    total_mtm = total_booked = total_risk = 0.0
    total_real = total_unreal = 0.0   # ── FLEET_HERO_20261218 ──
    total_open = online = n_old = 0
    risk_known = False
    offline_names: List[str] = []
    items: List[Dict[str, Any]] = []
    mach: List[Dict[str, Any]] = []
    strat_machines: Dict[str, int] = {}
    strat_tot: Dict[str, float] = {}
    scope = pages.fleet_scope(devs, snaps, now)   # ── UI_FLEET_20261225 ── (TD-358, finding 11) who reports, whose figures are old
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
        total_real += _num(tot.get("realised")) or 0.0       # ── FLEET_HERO_20261218 ──
        total_unreal += _num(tot.get("unrealised")) or 0.0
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
                           "in_trade": bool(ol or r.get("state") == "OPEN"),
                           # ── FLEET_STRAT_DETAIL_20261221 ── (TD-311) what the box opens to: pages.strategy_detail, the
                           # website's own reading (legs, marks, stops, targets, the bars), as data
                           "id": str(r.get("id") or "") or None,
                           "detail": pages.strategy_detail(d["key"], s, r, legs.get(d["key"]) or [], d.get("app_version"))   # ── FLEET_STRAT_ONE_20261221 ── its version, for the note
                           if legs is not None and r.get("id") else None})
            strat_machines[name] = strat_machines.get(name, 0) + 1
            strat_tot[name] = strat_tot.get(name, 0.0) + float(r.get("gross") or 0)
        n_un = int(unacked.get(d["key"], 0))
        kite_bad = isinstance(broker, dict) and not broker.get("trade_ready")
        problem = st_cls in ("bad", "warn", "paused") or n_un > 0 or kite_bad or bool(data.get("error"))
        mach.append({
            "key": d["key"], "label": d["label"], "status": st_cls, "status_text": st_txt,
            "version": d.get("app_version"), "update_to": min_version if old else None,
            "last_seen": d.get("last_seen"), "updated_at": s.get("ts") if s else None,
            "as_of": scope["old"].get(d["key"]),   # ── UI_FLEET_20261225 ── its figures are old, from this time (None: current)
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
        if kite_bad and pages.kite_attention_due(data, now):   # ── KITE_ATTN_HOURS_20261218 ── (pages.fleet_page's rule)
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
               "text": strategies.say(a.get("summary")), "ts": a["ts"]} for a in attention[:5]]   # ── UI_FLEET_20261225 ── code names
    feed_rows = [{"ts": r["ts"], "icon": pages._ev_icon(r), "kind": r.get("kind"), "key": r["device_key"],
                  "machine": labels.get(r["device_key"], str(r["device_key"])[:8]), "text": strategies.say(r.get("summary"))}
                 for r in feed]
    split_ok = abs(total_real + total_unreal - total_mtm) < 0.01   # ── FLEET_HERO_20261218 ── the parts make the whole
    return {
        "ok": True,
        "user": {"username": user.get("username"), "role": user.get("role")},
        "now": now, "day": today, "min_version": min_version,
        "totals": {
            "mtm": _num(total_mtm), "booked": _num(total_booked), "open_legs": total_open,   # ── FLEET_APP_VIEWS_20261216 ── unrounded (DEF-192)
            "risk_to_stops": _num(total_risk) if risk_known and total_open else None,
            "realised": _num(total_real) if split_ok else None,       # ── FLEET_HERO_20261218 ── closed / open,
            "unrealised": _num(total_unreal) if split_ok else None,   # unrounded as the rest (DEF-192)
            "online": online, "machines": len(devs), "out_of_date": n_old, "not_reporting": offline_names,
            # ── UI_FLEET_20261225 ── the website's own words beside and under the total; all_old = no current figure in it
            "scope": scope["text"], "includes": scope["includes"], "all_old": scope["all_old"],
            "unacked": un_total, "oldest_unacked": min((a["ts"] for a in attention), default=None),
        },
        "fleet_series": _fleet_points(series, [d["key"] for d in devs]),
        "attention": alerts + items,
        "attention_more": max(un_total - min(len(attention), 5), 0),
        "machines": mach,
        "strategies": [{"name": c, "machines": strat_machines[c], "mtm": _num(strat_tot[c])} for c in cols],
        "feed": feed_rows,
    }


# ── FLEET_WIDGET_20261223 ── (TD-330) ────────────────────────────────────────────────────────────────────────────────
def widget(f: Dict[str, Any]) -> Dict[str, Any]:
    """facts() cut down to what the iPhone widget draws, field by field: no licence key, leg, price or account name."""
    t = f["totals"]
    legs: Dict[str, int] = {}
    for m in f["machines"]:
        for s in m["strategies"]:
            legs[s["name"]] = legs.get(s["name"], 0) + s["open_legs"]
    return {
        "ok": True, "now": f["now"], "day": f["day"],
        "totals": {k: t[k] for k in ("mtm", "realised", "unrealised", "open_legs", "online", "machines")},
        "series": f["fleet_series"],
        "attention": [{"machine": a["machine"], "text": a["text"][:140]} for a in f["attention"][:3]],
        "attention_count": len(f["attention"]) + f["attention_more"],
        "machines": [{"label": m["label"], "status": m["status"], "status_text": m["status_text"], "last_seen": m["last_seen"],
                      "as_of": m["as_of"],   # ── UI_FLEET_20261225 ──
                      "kite": (m["kite"] or {}).get("state"), "mtm": m["mtm"], "open_legs": m["open_legs"],
                      "problem": m["problem"]} for m in f["machines"]],
        "strategies": [{"name": s["name"], "mtm": s["mtm"], "open_legs": legs.get(s["name"], 0)} for s in f["strategies"]],
    }


# ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) the website's other reading pages, as data ──────────────────────────
def _who(user: Dict[str, Any]) -> Dict[str, Any]:
    return {"username": user.get("username"), "role": user.get("role")}


def _machines(devs) -> List[Dict[str, Any]]:
    """The machine pickers: in the website's order (store.devices)."""
    return [{"key": d["key"], "label": d["label"]} for d in devs]


def _event(r: Dict[str, Any], labels: Dict[str, str]) -> Dict[str, Any]:
    return {"ts": r["ts"], "icon": pages._ev_icon(r), "kind": r.get("kind"), "key": r["device_key"],
            "machine": labels.get(r["device_key"], str(r["device_key"])[:8]), "text": strategies.say(r.get("summary"))}   # ── UI_FLEET_20261225 ──


def _position(lg: Dict[str, Any], marks: Any) -> Dict[str, Any]:
    """One open position of pages.machine_page. ── UI_FLEET_20261225 ── (TD-358, finding 25) name, contract, ltp, stale and pnl are the
    website's words and figures; the fields before them are as they were, for an older app."""
    x = lg["data"]
    ltp, stale, pnl = pages.leg_now(x, marks)
    return {"symbol": x.get("symbol"), "side": "SELL" if x.get("short") else "BUY", "qty": x.get("qty"), "entry": _price(x.get("entry")),
            "strategy": lg.get("strategy_id"), "entry_ts": x.get("entry_ts"),
            "name": strategies.codename(lg.get("strategy_id")) or lg.get("strategy_id"), "contract": pages.contract(x.get("symbol"), x.get("short")),
            "ltp": _price(ltp), "stale": stale, "pnl": _num(pnl)}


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
    marks = data.get("marks") if is_today and isinstance(data.get("marks"), dict) else None   # ── UI_FLEET_20261225 ──
    return {
        "ok": True, "user": _who(user), "now": now, "day": today, "badge": badge,
        "machine": {
            "key": d["key"], "label": d["label"], "status": st_cls, "status_text": st_txt,
            "version": d.get("app_version"), "update_to": min_version if old else None, "tier": d.get("tier") or "",
            "relay": bool(d.get("relay", 1)), "channel": channel, "last_seen": d.get("last_seen"),
            "updated_at": s.get("ts") if s else None, "kite": _kite(broker),
            "as_of": pages.old_since(d, s, now),   # ── UI_FLEET_20261225 ── (TD-358, finding 11)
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
        "positions": [_position(lg, marks) for lg in open_legs],
        # ── UI_FLEET_20261225 ── does this machine's app send live prices, and if not, the website's line that says so
        "prices": marks is not None,
        "prices_note": pages._no_prices_note(d.get("app_version")) if marks is None and is_today and open_legs else "",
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
    err = pages.is_error(r)   # ── UI_FLEET_20261225 ── (TD-358, finding 26) Debug with Claude beside errors only
    try:
        dbg = debug_link.url(labels.get(r["device_key"], "a machine"), r) if user.get("role") == "admin" and err else None
    except Exception:
        dbg = None
    acked = bool(r.get("ack_user"))
    return {"id": int(r["id"]), "ts": r["ts"], "key": r["device_key"],
            "machine": labels.get(r["device_key"], str(r["device_key"])[:8]), "kind": r["kind"],
            "codename": r.get("codename") or None, "text": strategies.say(r.get("summary")),   # ── UI_FLEET_20261225 ──
            "ack": {"user": r["ack_user"], "ts": r.get("ack_ts"), "note": r.get("ack_note") or ""} if acked else None,
            "can_ack": not acked and r["kind"] != "SYSTEM_ALERT", "is_error": err,   # ── UI_FLEET_20261225 ── is_error
            "cause": (dg or {}).get("cause"), "fix": (dg or {}).get("fix"), "debug_url": dbg}


def alerts(user: Dict[str, Any], devs, rows, device: str, unacked_only: bool, days: int, strategy: str, names,
           now: float, badge: int = 0) -> Dict[str, Any]:
    labels = {d["key"]: d["label"] for d in devs}
    return {"ok": True, "user": _who(user), "now": now, "badge": badge,
            "filters": {"device": device, "unacked": bool(unacked_only), "days": days, "strategy": strategy},
            "machines": _machines(devs), "strategies": list(names), "alerts": [_alert(user, labels, r) for r in rows]}


def trades(user: Dict[str, Any], devs, legs, f: Dict[str, Any], now: float, badge: int = 0,
           names=()) -> Dict[str, Any]:   # ── UI_FLEET_20261225 ── names: the strategies to pick from, [{id, name}]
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
                     # ── UI_FLEET_20261225 ── (TD-358, finding 25) the website's words
                     "name": strategies.codename(r.get("strategy_id")) or r.get("strategy_id"), "contract": pages.contract(x.get("symbol"), x.get("short")),
                     "qty": x.get("qty"), "entry": _price(x.get("entry")),
                     "exit": _price(x.get("exit")) if x.get("exit") is not None else None,
                     "net": None if is_open else _num(x.get("net")), "open": is_open, "reason": str(x.get("reason") or "")})
    return {"ok": True, "user": _who(user), "now": now, "badge": badge,
            "filters": {"device": list(f["device"]), "strategy": f["strategy"], "from": f["from"], "to": f["to"]},
            "machines": _machines(devs), "strategies": list(names),   # ── UI_FLEET_20261225 ──
            "totals": {"legs": len(legs), "open": n_open, "net": _num(net)}, "legs": rows}


def timeline(user: Dict[str, Any], devs, rows, day: str, device: str, today: str, now: float,
             badge: int = 0) -> Dict[str, Any]:
    labels = {d["key"]: d["label"] for d in devs}
    return {"ok": True, "user": _who(user), "now": now, "badge": badge, "day": day, "today": today,
            "live": day == today, "filters": {"day": day, "device": device}, "machines": _machines(devs),
            "events": [dict(_event(r, labels), received_at=r.get("received_at")) for r in rows]}


# ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) the Day summary (a day, or a period with its analytics tabs) and Health ───
def _finite(v: Any) -> Any:
    """Everything JSON can carry: a non-finite number (a sum over a broken value) becomes None, recursively."""
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict):
        return {k: _finite(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_finite(x) for x in v]
    return v


def _r(v: Any, nd: int) -> Optional[float]:
    """A percentage (nd=1) or a ratio (nd=2) as the website prints it: round() picks the digits "{:.Nf}" prints."""
    try:
        x = float(v)
    except Exception:
        return None
    return round(x, nd) if math.isfinite(x) else None


def _mins(s: Any) -> Optional[int]:
    """day_analytics._hold's whole minutes (it prints "2h 05m" / "1d 3h" / "7m" from them)."""
    if s is None:
        return None
    try:
        return int(round(float(s) / 60))
    except Exception:
        return None


def _pct(n: Any, d: Any) -> Optional[float]:
    return _r(n / d * 100, 1) if d else None


def _ev3(c: Dict[str, Any]) -> Dict[str, int]:
    """The "events streamed" line of a Day summary card."""
    return {"entries": c.get("TRADE_ENTRY", 0) + c.get("GROUP_ENTRY", 0),
            "exits": c.get("TRADE_EXIT", 0) + c.get("GROUP_EXIT", 0),
            "critical": c.get("CRITICAL", 0) + c.get("ORDER_REJECTED", 0)}


def _quick(today: str) -> List[Dict[str, str]]:
    """pages._day_filters' quick picks: today, this week (from Wednesday, the day after the weekly expiry), this month, the last 30 days."""
    t = datetime.strptime(today, "%Y-%m-%d")
    picks = (("Today", t, t), ("This week", t - timedelta(days=(t.weekday() - 2) % 7), t),
             ("This month", t.replace(day=1), t), ("Last 30 days", t - timedelta(days=29), t))
    return [{"label": n, "from": a.strftime("%Y-%m-%d"), "to": b.strftime("%Y-%m-%d")} for n, a, b in picks]


def _day_base(user, devs, d_from, d_to, today, now, picked, badge) -> Dict[str, Any]:
    return {"ok": True, "user": _who(user), "now": now, "badge": badge, "from": d_from, "to": d_to, "today": today,
            "live": d_to == today, "filters": {"from": d_from, "to": d_to, "device": list(picked)},
            "machines": _machines(devs), "quick": _quick(today)}


def _day_totals(n: int, sums, devs, old) -> Dict[str, Any]:
    """── UI_FLEET_20261225 ── (TD-358, finding 11) how many of the day's machines report, and the line that names the rest."""
    quiet = [k for k in (old or {}) if any(s["device_key"] == k for s in sums)]
    return {"machines": n, "reporting": max(n - len(quiet), 0), "includes": pages._day_reporting(n, sums, devs, old)[1]}


def day(user: Dict[str, Any], devs, sums, counts, day: str, today: str, now: float, picked=(),
        badge: int = 0, old=None,   # ── UI_FLEET_20261225 ── old = {machine: the time its figures of today are from}
        open_entry=None) -> Dict[str, Any]:   # ── CHARGES_OPEN_LEGS_20261231 ── {machine: {legs, charges}}: entry charges of open legs
    """pages.day_page as data: the fleet's booked and after-charges, a card per machine with its strategies."""
    labels = {d["key"]: d["label"] for d in devs}
    cards, fleet_r, fleet_n = [], 0.0, 0.0
    for s in sorted(sums, key=lambda x: labels.get(x["device_key"], "")):
        t = s["totals"] or {}
        fleet_r += float(t.get("realised") or 0)
        fleet_n += pages.booked_net(t) or 0.0
        cards.append({
            "key": s["device_key"], "label": labels.get(s["device_key"], s["device_key"][:8]), "ts": s["ts"],
            "as_of": (old or {}).get(s["device_key"]),   # ── UI_FLEET_20261225 ──
            "open_entry": (open_entry or {}).get(s["device_key"]),   # ── CHARGES_OPEN_LEGS_20261231 ──
            "events": _ev3(counts.get(s["device_key"], {})),
            "realised": _num(t.get("realised")), "charges": float(t.get("charges") or 0),
            "net": _num(pages.booked_net(t)), "closed_trades": t.get("closed_trades"),
            "open_legs": t.get("open_legs", 0) or 0,
            "unrealised": _num(t.get("unrealised")) if t.get("open_legs") else None,
            "strategies": [{"name": str(r.get("codename") or r.get("id")), "closed": r.get("closed_trades"),
                            "booked": _num(r.get("realised")), "open_legs": r.get("open_legs") or 0,
                            "unrealised": _num(r.get("unrealised")) if r.get("open_legs") else None}
                           for r in s["rows"] if r.get("state") != "IDLE"]})
    return _finite(dict(_day_base(user, devs, day, day, today, now, picked, badge), mode="day", day=day,
                        totals=dict({"booked": fleet_r, "net": fleet_n}, **_day_totals(len(sums), sums, devs, old)), cards=cards))


def day_range(user: Dict[str, Any], devs, sums, counts, d_from: str, d_to: str, today: str, now: float, picked=(),
              view: str = "summary", legs=None, an=None, badge: int = 0,
              old=None, open_entry=None) -> Dict[str, Any]:   # ── UI_FLEET_20261225 ── ── CHARGES_OPEN_LEGS_20261231 ──
    """pages.day_range_page as data. Summary: the fleet's totals, a card per machine, one row per day (the same sums,
    pages.range_numbers). Another tab: that tab's numbers from day_analytics, from the same inputs as the website
    (machines that send their ledger are read from it: `source` names them)."""
    labels = {d["key"]: d["label"] for d in devs}
    per_dev, per_day = pages.range_numbers(sums)
    view = day_analytics.view_of(view)
    out = dict(_day_base(user, devs, d_from, d_to, today, now, picked, badge), mode="range", view=view,
               views=[{"key": k, "label": n} for k, n in day_analytics.VIEWS], days_with_summary=len(per_day))
    if view != "summary":
        a_s, a_l, cov = an if an else (sums, legs or [], set())
        keys = list(picked) or [d["key"] for d in devs]
        out["source"] = {"ledger": [labels.get(k, k) for k in keys if k in cov],
                         "other": [labels.get(k, k) for k in keys if k not in cov]}
        out["ledger_by"] = "exit"   # ── STATEMENT_20261224 ── (DEF-247) the app says "closed"; an older portal sends nothing: "entered"
        out["analytics"] = analytics(view, a_s, a_l, d_from, d_to)
        return _finite(out)
    fleet_r = sum(m["r"] for m in per_dev.values())
    fleet_ch = sum(m["ch"] for m in per_dev.values())
    cards = []
    for key, m in sorted(per_dev.items(), key=lambda kv: labels.get(kv[0], "")):
        cards.append({"key": key, "label": labels.get(key, key[:8]), "days": m["days"], "last_ts": m["ts"],
                      "open_entry": (open_entry or {}).get(key),   # ── CHARGES_OPEN_LEGS_20261231 ──
                      "events": _ev3(counts.get(key, {})), "booked": m["r"], "charges": m["ch"], "net": m["r"] - m["ch"],
                      "closed": m["n"], "net_per_day": (m["r"] - m["ch"]) / m["days"] if m["days"] else None,
                      "strategies": [{"name": name, "closed": v[0], "booked": v[1]}
                                     for name, v in sorted(m["st"].items(), key=lambda kv: -kv[1][1])]})
    by_day = [{"day": k, "machines": d["m"], "closed": d["n"], "booked": d["r"], "charges": d["ch"], "net": d["r"] - d["ch"]}
              for k, d in sorted(per_day.items(), reverse=True)]
    out.update(totals={"booked": fleet_r, "charges": fleet_ch, "net": fleet_r - fleet_ch, "machines": len(per_dev),
                       "closed": sum(d["n"] for d in per_day.values()),
                       "includes": _day_totals(0, sums, devs, old)["includes"]},   # ── UI_FLEET_20261225 ──
               cards=cards, by_day=by_day)
    return _finite(out)


def analytics(view: str, sums, legs, d_from: str, d_to: str) -> Dict[str, Any]:
    """day_analytics._render's numbers for one tab (the same functions, the same empty cases and wording)."""
    days = day_analytics.daily(sums)
    trs = day_analytics.trades(legs, d_from, d_to)
    if not days and not trs:
        return {"empty": "No snapshot or trade in this period."}
    if view == "kpis":
        k = day_analytics.kpis(days, trs)
        b, w, dd = k["best"], k["worst"], k["dd"]
        return {"kpis": {
            "net": k["net"], "booked": k["booked"], "charges": k["charges"], "days": k["days"],
            "win_days": k["win_days"], "loss_days": k["loss_days"], "win_day_pct": _r(k["win_day_pct"], 1),
            "avg_day": k["avg_day"], "avg_win_day": k["avg_win_day"], "avg_loss_day": k["avg_loss_day"],
            "best": {"day": b["day"], "net": b["net"]} if b else None,
            "worst": {"day": w["day"], "net": w["net"]} if w else None,
            "pf_days": _r(k["pf_days"], 2), "dd": dd["dd"], "dd_peak_day": dd["peak_day"], "dd_low_day": dd["low_day"],
            "ret_dd": _r(k["ret_dd"], 2), "win_streak": k["win_streak"], "loss_streak": k["loss_streak"],
            "trades": k["trades"], "t_net": k["t_net"], "t_win_pct": _r(k["t_win_pct"], 1), "expectancy": k["expectancy"],
            "pf_trades": _r(k["pf_trades"], 2), "win_loss_size": _r(k["win_loss_size"], 2), "avg_win": k["avg_win"],
            "avg_loss": k["avg_loss"], "largest_win": k["largest_win"], "largest_loss": k["largest_loss"],
            "t_win_streak": k["t_win_streak"], "t_loss_streak": k["t_loss_streak"],
            "avg_hold_min": _mins(k["avg_hold"]), "median_hold_min": _mins(k["median_hold"]),
            "avg_hold_win_min": _mins(k["avg_hold_win"]), "avg_hold_loss_min": _mins(k["avg_hold_loss"])}}
    if view == "equity":
        if not days:
            return {"empty": "No Daily Summary in this period."}
        return {"equity": [{"day": d["day"], "net": d["net"]} for d in days], "end": sum(d["net"] for d in days)}
    if view == "strategies":
        return {"strategies": [{"name": s["name"], "closed": s["closed"], "booked": s["booked"], "days": s["days"],
                                "win_days_pct": _pct(s["win_days"], s["days"]), "best": s["best"], "worst": s["worst"],
                                "trades": s["trades"], "win_pct": _pct(s["wins"], s["trades"]),
                                "t_net": s["t_net"] if s["trades"] else None}
                               for s in day_analytics.strategies(sums, trs)]}
    if view == "exits":
        rows = day_analytics.exit_reasons(day_analytics.closed_legs(legs, d_from, d_to))
        if not rows:
            return {"empty": "No closed trade legs in this period."}
        return {"exits": [{"reason": r["reason"], "legs": r["legs"], "won_pct": _pct(r["wins"], r["legs"]),
                           "net": r["net"], "avg": r["net"] / r["legs"]} for r in rows]}
    if view == "time":
        hrs, wds = day_analytics.time_of_day(trs)
        if not hrs:
            return {"empty": "No closed trades in this period."}

        def rows(items, name):
            return [{"label": name(b["key"]), "trades": b["trades"], "win_pct": _pct(b["wins"], b["trades"]),
                     "net": b["net"], "avg": b["net"] / b["trades"]} for b in items]
        return {"hours": rows(hrs, lambda hh: f"{hh:02d}:00–{hh:02d}:59"),
                "weekdays": rows(wds, lambda i: day_analytics.WEEKDAYS[i])}
    if view in ("weekly", "monthly"):
        ps = day_analytics.periods(days, view)
        if not ps:
            return {"empty": "No Daily Summary in this period."}
        return {"periods": [{"label": p["label"], "days": p["days"], "win_days": p["win_days"], "loss_days": p["loss_days"],
                             "closed": p["closed"], "booked": p["booked"], "charges": p["charges"], "net": p["net"],
                             "cum": p["cum"]} for p in ps]}
    return {}


def health(user: Dict[str, Any], reports, now: float, badge: int = 0) -> Dict[str, Any]:
    """pages.health_page as data: the nightly reports, newest first; in each, the machines that need attention first."""
    out = []
    for r in reports:
        ms = [m for m in (r.get("machines") or []) if isinstance(m, dict)]
        ms = sorted(ms, key=lambda m: (m.get("status") != "attention", str(m.get("label") or "")))
        att = sum(1 for m in ms if m.get("status") == "attention")
        out.append({"id": r.get("id"), "day": r.get("day"), "author": r.get("author"), "created": r.get("created"),
                    "summary": str(r.get("summary") or ""), "ok": len(ms) - att, "attention": att,
                    "machines": [{"key": str(m.get("key") or ""), "label": str(m.get("label") or ""),
                                  "status": "attention" if m.get("status") == "attention" else "ok",
                                  "text": str(m.get("text") or "")} for m in ms]})
    return _finite({"ok": True, "user": _who(user), "now": now, "badge": badge, "reports": out})


def screener(user: Dict[str, Any], d: Dict[str, Any], now: float, badge: int = 0) -> Dict[str, Any]:
    """── STOCK_SCREENER_20261231 ── (TD-434) pages.screener_page as data: screener.view() with the page's own words."""
    return _finite({"ok": True, "user": _who(user), "now": now, "badge": badge, **d, "head": pages.screener_head(d), "foot": pages.SCREENER_FOOT})


# ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) Support: the website's Support menu and a machine's Support page ──────
# The same inputs as pages.support_home / pages.support_page, as plain data: each request with the website's own texts
# (pages._support_result's words, values printed as the website prints them), the Logs form's last read and its days,
# the Settings tab's answer laid out as the app's Settings page (support_schema: the rail, one strategy's groups and its
# config), the update box, the audit rows. Support tokens and Telegram link codes stay on the website.
def _str(v: Any) -> str:
    """pages.e's text, unescaped: '' for None, else str(v)."""
    return "" if v is None else str(v)


def _int(v: Any) -> int:
    try:
        return int(v or 0)
    except Exception:
        return 0


def _pre_text(obj: Any, limit: int = 200_000) -> str:
    """pages._pre's text."""
    txt = obj if isinstance(obj, str) else json.dumps(obj, indent=1, default=str, ensure_ascii=False)
    return txt[:limit] + "\n… (cut)" if len(txt) > limit else txt


def _result_data(kind: str, raw: Any, now: float = 0.0) -> Dict[str, Any]:   # ── UI_FLEET_20261225 ── now: when it was answered
    """pages._support_result's body for an answer that worked."""
    d = raw if isinstance(raw, dict) else {}
    if kind == "logs":
        if "days" in d:
            return {"days": [[_str(x.get("file")), _int(x.get("size_bytes"))] for x in (d.get("days") or []) if isinstance(x, dict)]}
        lines = [_str(ln) for ln in (d.get("lines") or [])]
        return {"file": _str(d.get("file")), "matched": _int(d.get("matched")), "total": _int(d.get("total_lines")),
                "truncated": bool(d.get("truncated")), "missing": bool(d.get("missing")),
                "lines": [[ln, bool(pages._ERR_LINE.search(ln))] for ln in lines]}
    if kind == "health":
        errs = d["last_errors"] if isinstance(d.get("last_errors"), list) else []
        return {"kv": [[_str(k), strategies.say(json.dumps(v, default=str) if isinstance(v, (dict, list)) else _str(v))]
                       for k, v in d.items() if k != "last_errors"],
                "errors": [strategies.say(_str(x)) for x in errs],
                "points": [list(x) for x in pages.health_points(d, now)]}   # ── UI_FLEET_20261225 ── (TD-358, finding 25) [is it fine, words]
    if kind == "set":
        return {"setting": _str(d.get("setting")), "before": pages._val(d.get("before")), "after": pages._val(d.get("after")),
                "clamped": bool(d.get("clamped")), "backup": _str(d.get("backup")) if d.get("backup") else ""}
    if kind == "restart":
        return {k: _str(d.get(k)) for k in ("boot_id", "exits_in_s", "open_live_legs", "supervised")}
    if kind in ("update", "rollback"):
        return {k: _str(d.get(k)) for k in ("from_version", "to_version", "starts_in_s", "open_live_legs")}
    return {"pre": _pre_text(raw or {})}


def _req(r: Dict[str, Any], now: float) -> Dict[str, Any]:
    """One support request as pages._support_result shows it (who, when, its state, its answer)."""
    st = r.get("status")
    out = {"id": r.get("id"), "kind": r.get("kind"), "summary": _str(r.get("summary")), "status": st,
           "who": f'{_str(r.get("by"))}{" via Claude / CLI" if r.get("via") == "cli" else ""}',
           "created": r.get("created"), "result_at": r.get("result_at"), "mark": pages._state_mark(r)}
    if st not in ("pending", "expired"):
        res = r.get("result") or {}
        out["ok"] = bool(res.get("ok"))
        if out["ok"]:
            out["data"] = _result_data(str(r.get("kind") or ""), res.get("data"), r.get("result_at") or now)
        else:
            out["error"] = _str(res.get("error") or "failed")
            out["hint"] = pages.refusal_hint(r.get("kind"), res.get("error"))   # ── ACTIONS_ANSWER_20261216 ── (DEF-193)
    return out


def _support_on(d: Dict[str, Any]) -> bool:
    return bool(int(d.get("support_on", 1) if d.get("support_on") is not None else 1))


def _last(r: Dict[str, Any], now: float) -> Dict[str, Any]:
    """── UI_FLEET_20261225 ── the line of the list: what was asked, when, by whom, in code names. Not the answer itself: the page
    does not show it, and a viewer, who may only run the health check, would read an admin's settings or log in it."""
    return dict({k: v for k, v in _req(r, now).items() if k not in ("data", "error", "hint")}, summary=strategies.say(r.get("summary")))


def support_home(user: Dict[str, Any], devs, latest: Dict[str, Any], now: float, badge: int = 0) -> Dict[str, Any]:
    """pages.support_home as data: every machine with its version, when it was seen, its remote-support switch and its
    last request."""
    return _finite({"ok": True, "user": _who(user), "now": now, "badge": badge,
                    "machines": [{"key": d["key"], "label": d["label"], "version": d.get("app_version"),
                                  "last_seen": d.get("last_seen"), "support_on": _support_on(d),
                                  "last": _last(latest[d["key"]], now)
                                  if d["key"] in latest else None} for d in devs]})


def _log_days(now: float, current: str = "") -> List[List[str]]:
    """pages._day_options: Today, Yesterday, the 8 days before, an older day read before, backend.log."""
    today = datetime.fromtimestamp(now, pages.IST).date()
    y = (today - timedelta(days=1)).isoformat()
    opts, listed = [["", "Today"], [y, "Yesterday"]], {"", y, "backend"}
    for i in range(2, 10):
        day = today - timedelta(days=i)
        listed.add(day.isoformat())
        opts.append([day.isoformat(), day.strftime("%a %d %b")])
    if current and current not in listed:
        opts.append([current, current])
    opts.append(["backend", "backend.log (the process log)"])
    return opts


def _show(v: Any) -> str:
    return ("ON" if v else "OFF") if isinstance(v, bool) else pages._val(v)


def _settings(sreq: Optional[Dict[str, Any]], setres: Any, now: float, refreshing: bool = False,
              pick: Optional[str] = None) -> Dict[str, Any]:
    """pages._settings_view as data: the changes since the last read, the read's state, the global switch, the app's
    rail of strategies (licensed ones, in the app's order; two or more switched off fold into Others) and ONE strategy
    (pick, else the first not switched off) with its groups from support_schema and its config, the machine's app
    settings and licence entitlements, and the strategy files the licence does not show."""
    sets = setres if isinstance(setres, list) else ([setres] if setres else [])
    out: Dict[str, Any] = {"changes": [_req(r, now) for r in sets]}
    if sreq is None:
        return dict(out, state="none")
    if sreq.get("status") == "pending":
        return dict(out, state="pending", asked=sreq.get("created"))
    res = sreq.get("result") or {}
    if sreq.get("status") == "expired" or not res.get("ok"):
        return dict(out, state="failed", request=_req(sreq, now))
    d = res.get("data") or {}
    gc = d.get("global_config") or {}
    modes = d.get("mode_values") or ["OFF", "PAPER", "LIVE", "PAPER_LIVE"]
    mode_key = d.get("mode_key") or "trade_execution_mode"
    ent = d.get("entitlements") or {}
    allowed = ent.get("strategies") if isinstance(ent.get("strategies"), list) else None
    cfgs = {s: c for s, c in (d.get("strategies") or {}).items() if isinstance(c, dict)}
    hidden = [s for s in cfgs if allowed is not None and "*" not in allowed and s not in allowed]
    order = {s: i for i, s in enumerate(support_schema.ORDER)}
    sids = sorted([s for s in cfgs if s not in hidden], key=lambda s: (order.get(s, 999), s))
    out.update(state="ok", result_at=sreq.get("result_at"), today=pages.day_of(sreq.get("result_at")) == pages.day_of(now),
               version=_str(d.get("version") or "?"), ui_level=_str(d.get("ui_level") or ""), trade_on=bool(gc.get("trade_on")),
               refreshing=bool(refreshing), mode_key=mode_key, modes=list(modes), hidden=sorted(hidden), rail=[], pick=None,
               strategy=None,
               app_settings=[[pages.humanize_app(k), _str(k), _show(v)] for k, v in pages._flat(d["app_settings"])]
               if d.get("app_settings") else [],
               entitlements=[[_str(k), _show(v)] for k, v in pages._flat(ent)] if ent else [])
    if sids:
        if pick not in sids:
            pick = next((s for s in sids if pages._mode_cls(cfgs[s].get(mode_key)) != "off"), sids[0])
        off = [s for s in sids if pages._mode_cls(cfgs[s].get(mode_key)) == "off"]
        for s in sids:
            name, _sub = support_schema.META.get(s) or [s, ""]
            mode = cfgs[s].get(mode_key)
            out["rail"].append({"sid": s, "name": name, "code": pages._codename(s), "mode": pages._mode_label(mode),
                                "cls": pages._mode_cls(mode), "accent": support_schema.ACCENT.get(s, "#7c6cf0"),
                                "other": len(off) >= 2 and s in off})
        cfg = cfgs[pick]
        name, sub = support_schema.META.get(pick) or [pick, ""]
        groups = support_schema.SCHEMA.get(pick) or [{"title": "Execution", "items": [
            {"kind": "field", "label": "Mode", "helper": "OFF = no entry · PAPER = simulated · LIVE = real orders.",
             "ctls": [{"ctl": "mode", "options": list(modes), "path": mode_key}]}]}]
        groups, values, sfx = _form(groups, cfg)
        out.update(pick=pick, strategy={"sid": pick, "name": name, "sub": sub, "code": pages._codename(pick),
                                        "mode": pages._mode_label(cfg.get(mode_key)), "cls": pages._mode_cls(cfg.get(mode_key)),
                                        "groups": groups, "values": values, "suffix": sfx},
                   mode_text=dict(pages.MODE_TEXT))
    return out


def _form(groups: List[Dict[str, Any]], cfg: Dict[str, Any]):
    """A strategy's groups as the website draws them, for the app: each repeat drawn out into one field per list element
    (pages._repeat_html), each grid row's side (S·CE / B·PE), and every control's starting value and type exactly as the
    website's form holds them (pages._ctl: the value it submits, t.<path>) → (groups, {path: [raw, vtype]},
    {path: suffix text}). The app sends back only the values the user changed; the portal types and compares them as
    the website's Save does."""
    values: Dict[str, List[str]] = {}
    sfx: Dict[str, str] = {}

    def ctl(c: Dict[str, Any]) -> None:
        path = c["path"]
        cur = pages._pget(cfg, path)
        if cur is None and "default" in c:
            cur = c["default"]
        vt = c.get("vtype") or pages._vtype_of(cur, c)
        k = c["ctl"]
        if k == "select":
            raw = ("true" if cur else "false") if vt == "bool" else ("" if cur is None else str(cur))
        elif k == "number":
            raw = pages._val(cur) if cur is not None else ""
        elif k == "bool":
            raw = "true" if cur else "false"
        elif k == "multi":
            raw, vt = json.dumps([str(x) for x in (cur if isinstance(cur, list) else [])]), "json"
        elif k == "json":
            raw = json.dumps(cur) if cur is not None else ""
        else:   # mode, seg, text, time
            raw = "" if cur is None else str(cur)
        values[path] = [raw, vt]
        if c.get("suffix"):
            sfx[path] = pages.SUB_RE.sub(lambda m: pages._val(pages._pget(cfg, m.group(1))), c["suffix"])

    out = []
    for g in groups:
        items: List[Dict[str, Any]] = []
        for it in g["items"]:
            if it["kind"] == "repeat":
                for i, el in enumerate(pages._pget(cfg, it["over"]) or []):
                    if not isinstance(el, dict):
                        continue
                    hp = it.get("helper")
                    c = dict(it["ctl"], path=it["ctl"]["path"].replace("{i}", str(i)))
                    items.append({"kind": "field", "label": pages.SUB_RE.sub(lambda m: pages._val(el.get(m.group(1))), it["label"]),
                                  "helper": hp.get(str(el.get("action") or ""), hp.get("*", "")) if isinstance(hp, dict) else (hp or ""),
                                  "ctls": [c]})
            elif it["kind"] == "grid":
                rows = []
                for r in it["rows"]:
                    r = dict(r)
                    if r.get("side"):
                        leg = pages._pget(cfg, r["side"]) or {}
                        act = str(leg.get("action") or "") if isinstance(leg, dict) else ""
                        r["side_text"] = f'{"S" if act == "SELL" else "B"}·{str(leg.get("opt_type") or "") if isinstance(leg, dict) else ""}'
                        r["side_cls"] = "sell" if act == "SELL" else "buy"
                    rows.append(r)
                items.append(dict(it, rows=rows))
            else:
                items.append(it)
        out.append(dict(g, items=items))
    for g in out:
        for it in g["items"]:
            if it["kind"] == "field":
                for c in it["ctls"]:
                    ctl(c)
            elif it["kind"] == "grid":
                for r in it["rows"]:
                    for c in r["cells"]:
                        if "text" in c:
                            continue
                        ctl(c)
                        if c.get("unit"):
                            ctl({"ctl": "select", "path": c["unit"]["path"], "options": c["unit"]["options"]})
    return out, values, sfx


def _audit_detail(a: Dict[str, Any], key: str, label: str) -> str:
    t = str(a.get("detail") or "")
    if t.startswith(key):
        t = t[len(key):].strip()
    return t or label


def support(user: Dict[str, Any], d: Dict[str, Any], tab: str, reqs, audit_rows, now: float, devs=(), sreq=None,
            setres=None, refreshing: bool = False, pick: Optional[str] = None, min_version: Optional[str] = None,
            is_vps=None, badge: int = 0) -> Dict[str, Any]:
    """pages.support_page as data, for one tab: Health and Logs and Actions their requests (Logs also its form's last
    read and days), Settings the machine's settings (_settings), Actions the update box, Audit who did what. A viewer
    gets Health only, as on the website."""
    is_admin = user.get("role") == "admin"
    key = d["key"]
    out: Dict[str, Any] = {
        "ok": True, "user": _who(user), "now": now, "badge": badge, "tab": tab,
        "tabs": [{"key": t, "label": n} for t, n in pages.SUPPORT_TABS if is_admin or t == "health"],
        "machine": {"key": key, "label": d["label"], "support_on": _support_on(d), "last_seen": d.get("last_seen"),
                    "version": d.get("app_version"), "tier": d.get("tier") or ""},
        "machines": _machines(devs)}
    if tab in ("health", "logs", "actions"):
        out["requests"] = [_req(r, now) for r in reqs]
    if tab == "logs":
        last = next((r.get("args") for r in reqs if r.get("kind") == "logs" and not (r.get("args") or {}).get("list")), None) or {}
        out["form"] = {"day": str(last.get("day") or ""), "show": "errors" if last.get("errors") else "all",
                       "grep": str(last.get("grep") or ""), "from": str(last.get("from") or ""),
                       "to": str(last.get("to") or ""), "tail": str(last.get("tail") or "400")}
        out["days"] = _log_days(now, out["form"]["day"])
    if tab == "actions":
        out["update"] = {"is_vps": is_vps, "version": d.get("app_version"), "min_version": min_version,
                         "behind": bool(pages.out_of_date(d.get("app_version"), min_version))}
    if tab == "settings":
        out["settings"] = _settings(sreq, setres, now, refreshing, pick)
    if tab == "audit":
        out["audit"] = [{"ts": a.get("ts"), "who": _str(a.get("username")),
                         "what": pages._AUDIT_WORDS.get(a.get("action"), _str(a.get("action"))),
                         "detail": _audit_detail(a, key, d["label"])} for a in audit_rows]
    return _finite(out)
