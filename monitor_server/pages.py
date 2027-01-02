"""
monitor_server/pages.py — ── FLEET_MONITOR_20261127 ── (TD-110)

Server-rendered HTML for the portal. Every value from a device goes through e().

── FLEET_PORTAL_REDESIGN_20261127 ── (TD-127) the "Midnight" design Anbu chose (direction C + "Needs attention"):
a dark command view — fleet boxes, a Needs-attention strip, a live machines × strategies grid and a live feed —
the same look on every page, and a phone layout (machine rows with strategy chips, tabs at the bottom).

LIVE. A page made with live=True carries data-live on <main>; /static/app.js (same origin, no inline script:
CSP script-src 'self') re-fetches the page every 3 s with "X-Partial: 1" and swaps <main> when it changed —
not while you are typing in it — and keeps "Live · updated N s ago" current. Without JavaScript every page still
works (forms post, links navigate). No inline style attributes: the CSP (style-src 'self') would drop them, so the
heat colours are fixed classes (h-p1…h-p4 / h-n1…h-n4).
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from html import escape
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlencode

from store import IST, NFO_CLOSE_MIN   # ── MARKET_CLOCK_20261224 ──
import support_labels   # ── SUPPORT_UX2_20261215 ──
import support_schema   # ── SUPPORT_MIRROR_20261215 ──
import debug_link       # ── DEBUG_LINK_20261215 ──
import tg_commands      # ── TG_CHANNEL_20261215 ──
import day_analytics    # ── FLEET_DAY_ANALYTICS_20261215 ──
import known_causes     # ── DEBUG_LINK_20261215 ──
import sounds           # ── FLEET_SOUNDS_20261217 ── (TD-265) the header's ♪: alert sounds
import strategies       # ── UI_FLEET_20261225 ── (TD-358, finding 25) code names
import screener         # ── STOCK_SCREENER_20261231 ── (TD-434)

ONLINE_S = 150          # market open: the app checks in every 5 s (v12.0.30+) / 60 s (older); 150 s of slack
ONLINE_CLOSED_S = 420   # ── FLEET_RELAY_PER_MACHINE_20261127 ── (TD-116) market closed: every 300 s (+ slack)
LATE_S = 900
LIVE_POLL_MS = 3000


def e(v: Any) -> str:
    return escape("" if v is None else str(v), quote=True)


def inr(v: Any, sign: bool = True) -> str:
    """Indian grouping, as the app prints it: +₹1,28,667."""
    try:
        x = round(float(v))
    except Exception:
        return "—"
    s = str(abs(x))
    if len(s) > 3:
        h, t = s[:-3], s[-3:]
        g: List[str] = []
        while len(h) > 2:
            g.insert(0, h[-2:])
            h = h[:-2]
        if h:
            g.insert(0, h)
        s = ",".join(g) + "," + t
    pre = ("+" if x > 0 else "−" if x < 0 else "") if sign else ("−" if x < 0 else "")
    return f"{pre}₹{s}"


def money(v: Any, sign: bool = True) -> str:
    try:
        x = float(v)
    except Exception:
        return '<span class="muted">—</span>'
    cls = "pos" if round(x) > 0 else "neg" if round(x) < 0 else ""
    return f'<span class="{cls}">{inr(x, sign)}</span>'


def num(v: Any, nd: int = 2) -> str:
    try:
        return f"{float(v):,.{nd}f}"
    except Exception:
        return "—"


def hms(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(float(ts), IST).strftime("%H:%M:%S")
    except Exception:
        return "—"


def hm(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(float(ts), IST).strftime("%H:%M")
    except Exception:
        return "—"


def day_of(ts: Any) -> str:
    """── SETTINGS_FRESH_20261216 ── the IST day of a timestamp ('' when unreadable)."""
    try:
        return datetime.fromtimestamp(float(ts), IST).strftime("%Y-%m-%d")
    except Exception:
        return ""


def dt(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(float(ts), IST).strftime("%d %b %H:%M:%S")
    except Exception:
        return "—"


def entry_when(ts: Any, day: Any) -> str:
    """── FLEET_OPEN_CADENCE_20261127 ── a leg carried from an earlier day shows that day ("26 Nov 14:49:00"),
    so a row dated by its exit does not look like it was entered the same day."""
    try:
        d = datetime.fromtimestamp(float(ts), IST)
    except Exception:
        return "—"
    return d.strftime("%H:%M:%S") if d.strftime("%Y-%m-%d") == str(day) else d.strftime("%d %b %H:%M:%S")


def ago(ts: Any, now: float) -> str:
    try:
        s = int(now - float(ts))
    except Exception:
        return "never"
    if s < 90:
        return f"{max(s, 0)} s ago"
    if s < 5400:
        return f"{s // 60} min ago"
    if s < 172800:
        return f"{s // 3600} h ago"
    return f"{s // 86400} days ago"


def status(dev: Dict[str, Any], snap: Optional[Dict[str, Any]], now: float) -> tuple:
    if not dev.get("enabled", 1):
        return "paused", "Paused"
    age = now - float(dev.get("last_seen") or 0)
    market = bool(snap and snap.get("market_open"))
    if in_time(dev, snap, now):   # ── UI_FLEET_20261225 ── the same test, moved out: a paused machine needs it too
        return "ok", "Online"
    if age <= LATE_S:
        return "warn", "Late"
    return ("bad", "Offline") if market or _market_hours(now) else ("idle", "Offline")


def _market_hours(now: float) -> bool:
    d = datetime.fromtimestamp(now, IST)
    m = d.hour * 60 + d.minute
    return d.weekday() < 5 and 9 * 60 + 15 <= m <= NFO_CLOSE_MIN   # ── MARKET_CLOCK_20261224 ── 15:45 (was 15:30)


# ── UI_FLEET_20261225 ── (TD-358, finding 11) A MACHINE THAT WENT QUIET. It keeps its last figures, and the totals keep
# them too, but they are drawn grey and the time they are from is said: one rule for the website, the app's Fleet page
# (app_fleet) and the widget. Display only: no figure, alert or status changes.
def in_time(dev: Dict[str, Any], snap: Optional[Dict[str, Any]], now: float) -> bool:
    """The machine checked in within its own window. ── FLEET_RELAY_PER_MACHINE_20261127 ── (TD-116) the window follows
    its cadence: its last snapshot said the market was closed → it checks in every 5 min, not every minute."""
    return now - float(dev.get("last_seen") or 0) <= (ONLINE_S if bool(snap and snap.get("market_open")) else ONLINE_CLOSED_S)


def _day_complete(snap: Dict[str, Any]) -> bool:
    """The report was made after the market closed, or on a day without trading: nothing in it can change any more, so a
    laptop shut in the evening is not old. `trading_day` is the app's NSE calendar; an older app: Monday to Friday."""
    if snap.get("market_open"):
        return False
    d = datetime.fromtimestamp(float(snap.get("ts") or 0), IST)
    td = (snap.get("data") or {}).get("trading_day")
    return not (d.weekday() < 5 if td is None else td) or d.hour * 60 + d.minute >= NFO_CLOSE_MIN


def old_since(dev: Dict[str, Any], snap: Optional[Dict[str, Any]], now: float) -> Optional[float]:
    """The time a machine's figures of today are from, when they are old: it is past its window and its day is not
    complete. None = they are current, complete, or there are none of today."""
    s = snap or {}
    if in_time(dev, s, now) or s.get("day") != now_ist_day(now) or not (s.get("data") or {}).get("totals") or _day_complete(s):
        return None
    return float(s.get("ts") or 0) or None


def includes_text(old: List[tuple]) -> str:
    """old = [(machine, time of its figures, amount or None)] → "Includes Dev laptop as it was at 12:22 (−₹3,281). It is
    not reporting." Three are named, the rest counted. "" when there is none."""
    if not old:
        return ""
    names = [f"{label} as it was at {hm(ts)}" + (f" ({inr(v)})" if v is not None else "") for label, ts, v in old[:3]]
    if len(old) > 3:
        names.append(f"{len(old) - 3} more")
    return ("Includes " + (", ".join(names[:-1]) + " and " if len(names) > 1 else "") + names[-1]
            + (". It is not reporting." if len(old) == 1 else ". They are not reporting."))


def fleet_scope(devs, snaps, now: float) -> Dict[str, Any]:
    """What the fleet's total is made of: `old` {machine key: the time its figures are from}, `reporting` = machines in
    time, `text` = the words beside "Fleet MTM today", `includes` = the line under it, `all_old` = no current figure in it."""
    old: Dict[str, float] = {}
    named: List[tuple] = []
    rep = done = with_figures = 0
    for d in devs:
        s = snaps.get(d["key"]) or {}
        ok, ts = in_time(d, s, now), old_since(d, s, now)
        tot = ((s.get("data") or {}).get("totals") or {}) if s.get("day") == now_ist_day(now) else {}
        rep += ok
        with_figures += bool(tot)
        done += bool(ok or (tot and ts is None))   # its figures of today are current or complete
        if ts is not None:
            old[d["key"]] = ts
            named.append((d["label"], ts, tot.get("gross")))
    n, t = len(devs), datetime.fromtimestamp(float(now), IST)
    if t.weekday() < 5 and t.hour * 60 + t.minute >= NFO_CLOSE_MIN:   # the day is over: a machine that stopped after the close has it whole
        text = f"all {n} machines" if done == n else f"{done} of {n} machines reported to the close"
    else:
        text = f"all {n} machines" if rep == n else f"{rep} of {n} machines reporting"
    if n < 2:
        text = "no machine yet" if not n else "1 machine" if rep or done else "1 machine, not reporting"
    return {"old": old, "reporting": rep, "text": text, "includes": includes_text(named), "all_old": bool(old) and len(old) == with_figures}


def money_of(v: Any, old: Any = None) -> str:
    """money(), or the same figure in grey when it is old."""
    return f'<span class="muted">{inr(v)}</span>' if old else money(v)


# ── look ─────────────────────────────────────────────────────────────
CSS = """
/* ── FLEET_PORTAL_ARCADE_20261127 ── (TD-128) the Scalp app's Arcade theme (frontend/src/index.css, THEME_ARCADE_20260906):
   deep violet, magenta primary, cyan labels, neon-green profit, hot-pink loss; magenta grid horizon + faint scanlines in
   the page background only (cards are opaque); Orbitron headings, Space Grotesk UI (served from /static/fonts). */
@font-face{font-family:"Orbitron";font-style:normal;font-weight:400 900;font-display:swap;src:url("/static/fonts/orbitron.woff2") format("woff2")}
@font-face{font-family:"Space Grotesk";font-style:normal;font-weight:300 700;font-display:swap;src:url("/static/fonts/space-grotesk.woff2") format("woff2")}
:root{color-scheme:dark;--bg:#0b0621;--top:#0e0828;--panel:#160c3a;--panel2:#1d1148;--panel3:#211556;--line:#3b2a6e;--line2:#5a45a0;
--fg:#f2e9ff;--mut:#cdbff0;--dim:#a493d6;--faint:#8f7fc2;--up:#39ff8c;--dn:#ff4d6d;--amb:#ffd23f;--mag:#ff3cac;--cyan:#5ce1ff;
--vio:#ff3cac;--acc:#ff3cac;--ui:"Space Grotesk","Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;--disp:"Orbitron","Space Grotesk",sans-serif}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%;background-color:var(--bg);
background-image:repeating-linear-gradient(0deg,rgba(0,0,0,.16) 0 1px,transparent 1px 3px),
linear-gradient(180deg,#0b0621 0,#0b0621 55%,rgba(11,6,33,.35) 100%),
linear-gradient(rgba(255,60,172,.22) 1px,transparent 1px),linear-gradient(90deg,rgba(255,60,172,.22) 1px,transparent 1px);
background-size:100% 3px,100% 100%,100% 26px,44px 100%;background-attachment:fixed;min-height:100%}
body{margin:0;background:transparent;color:var(--fg);font:14px/1.45 var(--ui)}
::selection{background:rgba(255,60,172,.35)}
::-webkit-scrollbar{width:10px;height:10px}::-webkit-scrollbar-track{background:transparent}
::-webkit-scrollbar-thumb{background:#5a45a0;border-radius:2px;border:2px solid #0b0621}
a{color:var(--mag);text-decoration:none}a:hover{text-decoration:underline}
b,strong{font-weight:650}
.pos{color:var(--up)}.neg{color:var(--dn)}.muted{color:var(--dim)}.err{color:var(--dn)}
.top{display:flex;align-items:center;gap:18px;padding:10px 22px;background:var(--top);border-bottom:1px solid var(--line);box-shadow:0 1px 0 rgba(255,60,172,.25);position:sticky;top:0;z-index:5}
.logo{display:flex;gap:9px;align-items:center;font:700 14px var(--disp);letter-spacing:.08em;text-transform:uppercase;color:var(--fg);white-space:nowrap}.logo:hover{text-decoration:none}
.logo i{width:22px;height:22px;border-radius:5px;background:linear-gradient(135deg,#ff3cac,#5ce1ff);display:inline-block;box-shadow:0 0 12px rgba(255,60,172,.5)}
.nav{display:flex;gap:2px}.nav a{color:var(--mut);padding:6px 11px;border-radius:4px;font-weight:500;white-space:nowrap}
.nav a:hover{text-decoration:none;color:#fff}.nav a.on{background:rgba(255,60,172,.16);color:#fff;box-shadow:inset 0 -2px 0 var(--mag)}
.nb{background:var(--dn);color:#fff;border-radius:9px;padding:0 6px;font-size:11px;font-weight:700;margin-left:5px}
.live{margin-left:auto;display:flex;align-items:center;gap:7px;color:var(--mut);font-size:12px;white-space:nowrap}
.live b{width:8px;height:8px;border-radius:50%;background:var(--up);box-shadow:0 0 0 4px rgba(57,255,140,.18),0 0 10px rgba(57,255,140,.6)}
.live.bad b{background:var(--amb);box-shadow:0 0 0 4px rgba(255,210,63,.2)}
.who{display:flex;align-items:center;gap:8px;color:var(--dim);font-size:13px}.top .who{margin-left:12px}
.top:not(:has(.live)) .who{margin-left:auto}
main{padding:18px 22px 30px;margin:0 auto}
h1{font:700 19px var(--disp);text-transform:uppercase;letter-spacing:.06em;margin:0 0 14px;text-shadow:0 0 14px rgba(255,60,172,.45)}h2,h3{font-family:var(--disp);text-transform:uppercase;letter-spacing:.06em}h2{font-size:16px;margin:0}
button,.btn{font:inherit;font-size:12.5px;cursor:pointer;background:var(--panel2);color:#fff;border:1px solid var(--line2);
border-radius:4px;padding:6px 12px;white-space:nowrap;display:inline-block}button:hover,.btn:hover{filter:brightness(1.12)}
.btn:hover{text-decoration:none;border-color:var(--acc)}button.p{background:var(--mag);border-color:var(--mag);box-shadow:0 0 12px rgba(255,60,172,.35)}
button.danger{background:var(--dn);border-color:var(--dn);box-shadow:0 0 12px rgba(255,77,109,.35)}
input,select{font:inherit;color:var(--fg);background:#0e0828;border:1px solid var(--line2);border-radius:4px;padding:6px 9px}
input:focus,select:focus{outline:2px solid rgba(255,60,172,.55);outline-offset:0}
.k{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 15px;min-width:0}
.k small{display:block;color:var(--cyan);font-size:11px;letter-spacing:.08em;text-transform:uppercase}.k .v{font-size:24px;font-weight:750;letter-spacing:-.5px;margin-top:2px;white-space:nowrap}
.k .s{color:var(--dim);font-size:11.5px;margin-top:1px}
.hero{display:grid;grid-template-columns:1.45fr 1fr 1fr 1fr 1fr;gap:12px}
.k.big{display:flex;justify-content:space-between;align-items:flex-end;gap:10px}.k.big .v{font-size:31px}
.k.big svg{flex:0 1 180px;max-width:46%}
.kgrid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}
.att{margin:14px 0;background:rgba(255,77,109,.08);border:1px solid rgba(255,77,109,.45);border-radius:10px;padding:9px 14px;box-shadow:0 0 18px rgba(255,77,109,.12)}
.att h4{font:600 11px var(--disp);letter-spacing:.12em;color:var(--dn);margin:2px 0 4px;display:flex;gap:8px;align-items:center}
.att h4 span{background:var(--dn);color:#fff;border-radius:9px;padding:0 7px;letter-spacing:0}
.att .row{display:flex;gap:10px;align-items:center;padding:7px 0;border-top:1px solid rgba(255,77,109,.18)}
.att .row:first-of-type{border-top:0}.att .row .t{flex:1;min-width:0}.att .row time{color:var(--dim);font-size:12px}
.att form{margin:0}.att .more{font-size:12.5px;padding:6px 0 2px}
.side{display:grid;grid-template-columns:minmax(0,2.3fr) minmax(0,1fr);gap:14px;margin-top:14px}
.box{background:var(--panel);border:1px solid var(--line);border-radius:10px;min-width:0}
.box>h4{font:600 11px var(--disp);letter-spacing:.12em;color:var(--cyan);padding:12px 14px 6px;margin:0;display:flex;justify-content:space-between;gap:10px}
.box>h4 a{letter-spacing:0;font-weight:500}
.pad{padding:12px 14px}
.mx{padding:0 8px 6px;overflow-x:auto}
.mx table{border-collapse:separate;border-spacing:4px;width:100%}
.mx th{color:var(--dim);font-weight:500;font-size:12px;text-align:right;padding:4px 9px;white-space:nowrap}.mx th:first-child{text-align:left}
.mx td{padding:7px 9px;border-radius:9px;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;vertical-align:middle}
.mx td small{display:block;color:rgba(242,233,255,.62);font-size:11px;font-weight:400}
.mx td.nm{text-align:left}.mx td.nm a{color:var(--fg);font-size:15px;font-weight:650}
.mx td.nm small{color:var(--dim)}.mx td.tot{font-weight:750;font-size:15px}.mx td.dash{color:#3b2a6e}
.mx tr.fleet td{color:var(--mut);border-top:1px solid var(--line)}.mx tr.fleet td b{font-weight:700}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:7px;vertical-align:1px;background:var(--up);box-shadow:0 0 8px rgba(57,255,140,.6)}
.d-warn,.d-paused{background:var(--amb);box-shadow:0 0 8px rgba(255,210,63,.5)}.d-bad{background:var(--dn);box-shadow:0 0 8px rgba(255,77,109,.6)}.d-idle{background:var(--faint);box-shadow:none}
.live-dot{color:var(--up);text-shadow:0 0 6px rgba(57,255,140,.7)}
.h-p1{background:rgba(57,255,140,.10)}.h-p2{background:rgba(57,255,140,.18)}.h-p3{background:rgba(57,255,140,.28)}.h-p4{background:rgba(57,255,140,.42)}
.h-n1{background:rgba(255,77,109,.12)}.h-n2{background:rgba(255,77,109,.22)}.h-n3{background:rgba(255,77,109,.34)}.h-n4{background:rgba(255,77,109,.5)}
.h-0{background:var(--panel2)}
.tag,.badge{font-size:10.5px;font-weight:650;border-radius:20px;padding:1px 8px;margin-left:6px;vertical-align:2px;white-space:nowrap;display:inline-block}
.t-bad,.b-bad{background:rgba(255,77,109,.16);color:var(--dn)}.t-warn,.b-warn{background:rgba(255,210,63,.14);color:var(--amb)}
.b-ok{background:rgba(57,255,140,.12);color:var(--up)}.b-idle,.b-paused{background:rgba(143,127,194,.16);color:var(--mut)}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;color:var(--dim);font-size:11.5px;padding:2px 16px 12px}
.legend span{display:inline-flex;gap:6px;align-items:center}.sw{width:14px;height:10px;border-radius:3px;display:inline-block}
.feed{padding:0 14px 10px}
.side.fl>.box{display:flex;flex-direction:column;min-height:320px}
.side.fl>.box>.feed{flex:1 1 0;min-height:0;contain:size;overflow-y:auto;scrollbar-width:thin;scrollbar-color:transparent transparent}
.side.fl>.box>.feed:hover,.side.fl>.box>.feed:focus-within{scrollbar-color:var(--line2) transparent}.ev{display:flex;gap:9px;padding:8px 0;border-top:1px solid var(--line);font-size:13px;align-items:flex-start}
.ev:first-child{border-top:0}.ev time{color:var(--dim);font-variant-numeric:tabular-nums;min-width:38px}.ev .i{width:18px;text-align:center}
.ev .t{min-width:0;overflow-wrap:anywhere}
.mlist{display:none}
.mrow{padding:10px 12px;border-top:1px solid var(--line)}.mrow:first-child{border-top:0}
.mrow .h{display:flex;align-items:center;gap:4px}.mrow .h a{color:var(--fg);font-weight:650;font-size:15px}
.mrow .h .mt{margin-left:auto;font-weight:750;font-size:16px}
.mrow .sub{display:flex;justify-content:space-between;align-items:center;gap:8px;color:var(--dim);font-size:11.5px;margin:2px 0 7px}
.cells{display:flex;flex-wrap:wrap;gap:5px}.cells span{border-radius:8px;padding:4px 8px;font-size:12px;font-variant-numeric:tabular-nums}
.cells small{color:rgba(236,235,255,.6);margin-left:4px}.cells .none{color:var(--dim);border:1px dashed var(--line)}
.fleetrow{padding:10px 12px;border-top:1px solid var(--line);font-size:12px;color:var(--mut)}
.tbl{overflow-x:auto}.tbl table{border-collapse:collapse;width:100%}
.tbl th{color:var(--dim);font-weight:500;font-size:12px;text-align:left;padding:9px 12px;white-space:nowrap;border-bottom:1px solid var(--line)}
.tbl td{padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}.tbl tr:last-child td{border-bottom:0}
.tbl td.r,.tbl th.r{text-align:right;font-variant-numeric:tabular-nums}
.chip{font-size:10.5px;font-weight:700;border-radius:6px;padding:2px 7px;background:var(--panel2);color:var(--mut);letter-spacing:.3px;white-space:nowrap}
.k-CRITICAL,.k-ORDER_REJECTED{background:rgba(255,77,109,.18);color:var(--dn)}.k-SYSTEM_ALERT{background:rgba(255,210,63,.14);color:var(--amb)}
.k-TRADE_ENTRY,.k-GROUP_ENTRY{background:rgba(92,225,255,.14);color:var(--cyan)}.k-TRADE_EXIT,.k-GROUP_EXIT{background:rgba(57,255,140,.12);color:var(--up)}
.filters{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;margin-bottom:14px}
.filters label{font-size:12px;color:var(--dim);display:flex;flex-direction:column;gap:3px}
.filters .chk{flex-direction:row;align-items:center;gap:6px;padding-bottom:7px;color:var(--mut);font-size:13px}
.filters a{padding-bottom:7px}
form.inline{display:flex;gap:6px;margin:0}form.inline input{width:150px}
.acked{color:var(--mut);font-size:12.5px}.acked b{color:var(--up);font-weight:600}
.warnbox{border-left:3px solid var(--amb);padding:7px 11px;background:rgba(255,210,63,.07);border-radius:0 8px 8px 0;margin:8px 0;font-size:12.5px;color:var(--mut)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(380px,100%),1fr));gap:14px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px 16px;min-width:0}
.card h3{margin:0;font-size:14px;display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.meta{color:var(--dim);font-size:12px;margin:3px 0 10px}
.nums{display:grid;grid-template-columns:repeat(3,1fr);gap:8px 10px;margin-bottom:10px}
.nums small{display:block;color:var(--cyan);font-size:11px;letter-spacing:.04em}.nums div{font-weight:600}
.mhead{display:flex;align-items:flex-start;gap:14px;flex-wrap:wrap;margin-bottom:14px}.mhead h1{margin:0}
.mhead .back{color:var(--dim);font-size:13px}.mhead h1{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.admin{display:flex;gap:8px;flex-wrap:wrap}.admin form{margin:0}
.grid2{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:14px;margin-top:14px}
.login{max-width:380px;margin:9vh auto;background:var(--panel);border:1px solid var(--line2);border-radius:10px;padding:26px;box-shadow:0 0 30px rgba(255,60,172,.18)}
.login h2{font-size:18px;margin:0 0 6px;text-shadow:0 0 14px rgba(255,60,172,.45)}.login label{display:block;margin:12px 0 5px;color:var(--mut);font-size:13px}
.login input{width:100%;padding:9px 11px}.login button{width:100%;margin-top:18px;padding:10px;font-size:14px}
.login .brand{display:flex;gap:9px;align-items:center;font:700 12px var(--disp);margin-bottom:16px;color:var(--cyan);letter-spacing:.12em}
.login .brand i{width:22px;height:22px;border-radius:5px;background:linear-gradient(135deg,#ff3cac,#5ce1ff);box-shadow:0 0 12px rgba(255,60,172,.5)}
.login ol{padding-left:18px;color:var(--mut);font-size:13px;margin:6px 0}
.qr{background:#fff;padding:10px;border-radius:10px;width:210px;margin:10px 0}.qr svg{width:100%;height:auto;display:block}
.setupkey{font-family:ui-monospace,Menlo,monospace;font-size:13px;word-break:break-all;background:#0e0828;padding:7px 9px;border-radius:4px;border:1px solid var(--line)}
.small{font-size:12px}.foot{color:var(--dim);font-size:12px;margin-top:14px}
.mt{margin-top:14px}.att-wait{margin-bottom:14px}.grid2>div{min-width:0}.tbl td.r{white-space:nowrap}.box>h4 a{white-space:nowrap}
.tabs{display:none}
.empty{color:var(--dim);padding:14px}
/* ── FLEET_OUTDATED_WIDE_20261130 ── (TD-139) fill any screen: no width cap; big screens scale everything up a step */
@media (min-width:1800px){html{zoom:1.1}}@media (min-width:2200px){html{zoom:1.25}}@media (min-width:2800px){html{zoom:1.5}}@media (min-width:3400px){html{zoom:1.8}}
@media (max-width:1100px){.hero{grid-template-columns:1fr 1fr 1fr}.hero .k.big{grid-column:1/-1}.side,.grid2{grid-template-columns:1fr}
.kgrid{grid-template-columns:repeat(2,1fr)}}
@media (max-width:700px){.top{padding:9px 14px;gap:10px}.top .nav{display:none}main{padding:12px 12px 90px}
.hero{grid-template-columns:1fr 1fr;gap:8px}.k{padding:10px 12px}.k .v{font-size:20px}.k.big .v{font-size:27px}
.att .row{flex-wrap:wrap}.att .row .t{flex:1 1 70%}
.mx{display:none}.mx+.legend{display:none}.mlist{display:block}
.tabs{display:flex;position:fixed;bottom:0;left:0;right:0;background:var(--top);box-shadow:0 -1px 0 rgba(255,60,172,.25);border-top:1px solid var(--line);justify-content:space-around;
padding:7px 0 calc(10px + env(safe-area-inset-bottom));z-index:5}
.tabs a{font-size:10.5px;color:var(--dim);text-align:center;position:relative;min-width:56px}.tabs a.on{color:var(--mag)}.tabs a:hover{text-decoration:none}
.tabs a i{display:block;font-style:normal;font-size:17px;line-height:1.3}.tabs .nb{position:absolute;top:-3px;right:6px;margin:0}
.cards{grid-template-columns:minmax(0,1fr)}.nums{grid-template-columns:repeat(2,1fr)}
.tbl.stack table,.tbl.stack tbody,.tbl.stack tr,.tbl.stack td{display:block}.tbl.stack tr:first-child{display:none}
.tbl.stack tr{border-bottom:1px solid var(--line);padding:8px 0}.tbl.stack td{border:0;padding:2px 12px}
.filters label{flex:1 1 40%}.filters .chk{flex:0 1 auto}.filters select,.filters input{width:100%}form.inline input{width:100%}}
/* ── SUPPORT_DOOR_20261214 ── the Support page */
.subtabs{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 14px}.subtabs a{padding:7px 14px;border:1px solid var(--line);border-radius:999px;
color:var(--mut);font-size:13px;text-decoration:none}.subtabs a.on{border-color:var(--mag);color:var(--fg);box-shadow:0 0 10px rgba(255,60,172,.3)}
.rbox{padding:10px 14px;border-top:1px solid var(--line)}.rbox:first-of-type{border-top:0}.rhead{font-size:13px;margin-bottom:4px}
pre.log{margin:6px 0 0;padding:10px 12px;background:var(--bg);border:1px solid var(--line);border-radius:8px;font:12px/1.45 ui-monospace,Menlo,Consolas,monospace;
color:var(--mut);max-height:520px;overflow:auto;white-space:pre-wrap;word-break:break-word}pre.log b.bad{color:var(--dn);font-weight:600}
.warnbox.bad{border-left-color:var(--dn);background:rgba(255,77,109,.08);color:var(--fg)}.warnbox.ok{border-left-color:var(--up);background:rgba(57,255,140,.07)}
.kv{display:grid;grid-template-columns:max-content 1fr;gap:3px 14px;font-size:13px;padding:6px 0}.kv b{color:var(--dim);font-weight:500}
.tok{font:13px ui-monospace,Menlo,Consolas,monospace;word-break:break-all;padding:8px 10px;background:var(--bg);border-radius:8px;margin-top:6px}
.filters.keep input,.filters.keep select{min-width:90px}.filters.keep .wide{flex:2 1 220px}
/* ── SUPPORT_UX_20261215 ── Support menu, folded history, simple logs, settings cards */
.hist{margin:10px 0 0}.hist>summary{cursor:pointer;color:var(--mut);font-size:13px;padding:8px 2px}.hist>summary:hover{color:var(--fg)}
.hitem{border-top:1px solid var(--line)}.hitem>summary{cursor:pointer;font-size:13px;padding:8px 10px}.hitem>summary:hover{color:var(--fg)}
.quick{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}.quick form{margin:0}
.srow{display:flex;flex-wrap:wrap;gap:12px;align-items:center}.srow form{margin:0}
.sedit{display:flex;flex-wrap:wrap;gap:10px 18px;align-items:flex-end;margin-bottom:6px}.sfield{display:flex;gap:8px;align-items:flex-end;margin:0}
.sfield label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--dim)}.sfield input,.sfield select{min-width:90px}
.sfield label.chk{flex-direction:row;align-items:center;gap:6px}.mhead .switch{margin:0;display:flex;gap:8px;align-items:flex-end}
.mir .box.mt{margin-top:14px}.mhead2{display:flex;justify-content:space-between;align-items:center;padding:10px 14px;border-bottom:1px solid var(--line)}.mhead2 h4{margin:0}.mcols{display:grid;grid-template-columns:1fr 1fr;gap:12px 22px;align-items:start}@media(max-width:1000px){.mcols{grid-template-columns:1fr}}.mgroup{border:1px solid var(--line);border-radius:8px;padding:10px 12px;background:var(--panel)}.mtitle{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);margin-bottom:8px}.mfield{display:grid;grid-template-columns:minmax(150px,45%) 1fr;gap:10px;align-items:start;padding:7px 0;border-top:1px solid var(--line)}.mfield:first-of-type{border-top:0}.mfield.ind{padding-left:16px}.mfield .ml b{font-size:12px}.mfield .mh{font-size:11px;color:var(--dim);margin-top:3px;line-height:1.35}.mfield .mc{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.mfield .mc input[type=text],.mfield .mc input[type=number],.mfield .mc input[type=time],.mfield .mc select{min-width:90px;max-width:170px}.mfield .mc input.wide{max-width:none;width:100%;font-family:ui-monospace,monospace;font-size:11px}.mfield .mc label.chk{display:flex;align-items:center;gap:5px;font-size:11px;color:var(--dim)}.mnote{font-size:11px;color:var(--dim);margin:0 0 8px}.mgrid table td{padding:4px 6px}.mgrid input[type=number]{width:70px}.mgrid .mpair{display:flex;gap:4px;align-items:center}.mgrid td.sell{color:var(--bad)}.mgrid td.buy{color:var(--up)}/* SUPPORT_MIRROR_20261215: the app's Settings page, mirrored */.slay{display:grid;grid-template-columns:236px minmax(0,1fr);gap:14px;align-items:start;margin-top:14px}@media(max-width:900px){.slay{grid-template-columns:1fr}}.srail{display:flex;flex-direction:column;gap:4px}@media(min-width:901px){.srail{position:sticky;top:62px}}/* SUPPORT_RAIL_FIX_20261215: the rail sticks only beside the settings, never over them */.seg{display:inline-flex;gap:3px;background:rgba(0,0,0,.28);padding:3px;border-radius:6px;border:1px solid var(--line)}.segb{position:relative;padding:4px 14px;border-radius:4px;font-size:11px;font-weight:600;color:var(--dim);cursor:pointer;text-transform:uppercase;letter-spacing:.3px;--sel:#7c6cf0;user-select:none}.segb input{position:absolute;opacity:0;width:0;height:0;margin:0}.segb:has(input:checked){background:var(--sel);color:#fff}.segb.OFF{--sel:#8f7fc2}.segb.OFF:has(input:checked){color:#15102a}.segb.LIVE{--sel:#1f9d55}.segb.PAPER_LIVE{--sel:#b8860b}.segb:has(input:disabled){opacity:.45;cursor:not-allowed}.mir input:disabled,.mir select:disabled{opacity:.5;cursor:not-allowed}.mfield[hidden],.mgroup[hidden]{display:none}.dz{display:inline-flex;gap:4px;align-items:center}/* SUPPORT_ONE2ONE_20261215: the app's toggles, disabled and hidden fields */.sr{display:flex;align-items:center;gap:8px;padding:8px 10px 8px 12px;border-radius:8px;border:1px solid transparent;position:relative;overflow:hidden;text-decoration:none;color:var(--dim)}.sr:hover{text-decoration:none;background:rgba(255,255,255,.04)}.sr.on{background:color-mix(in srgb,var(--ac) 12%,transparent);border-color:color-mix(in srgb,var(--ac) 40%,transparent);color:#fff}.sr .bar{position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--ac);opacity:.55;border-radius:2px 0 0 2px}.sr.on .bar{opacity:1}.sr .dot{margin:0;width:8px;height:8px;border-radius:50%;flex-shrink:0;background:var(--dim);box-shadow:0 0 6px rgba(164,147,214,.4)}.sr .dot.live{background:var(--up);box-shadow:0 0 6px rgba(57,255,140,.5)}.sr .dot.paper{background:#7c6cf0;box-shadow:0 0 6px rgba(124,108,240,.5)}.sr .txt{min-width:0;display:flex;flex-direction:column}.sr .nm{font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.sr .sub{font-size:9px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim);margin-top:2px}.others{border:1px dashed var(--line);border-radius:8px;padding:4px}.others summary{cursor:pointer;padding:6px 10px;display:flex;flex-direction:column;list-style:none}.others summary .nm{font-size:13px;font-weight:600;color:var(--dim)}.others summary .sub{font-size:9px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim)}.sdetail .mir .box{margin-top:0}.mhead2 .mhl{display:flex;align-items:center;gap:10px;min-width:0}.mhead2 .mhr{display:flex;align-items:center;gap:8px}.idchip{font-size:10px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);border:1px solid var(--line);border-radius:4px;padding:3px 8px;background:var(--bg)}.mhead2 .nm{font-size:16px}.modechip{font-size:10px;letter-spacing:.08em;font-weight:700;border-radius:4px;padding:3px 8px;border:1px solid var(--line);color:var(--dim)}.modechip.live{color:var(--up);border-color:var(--up)}.modechip.paper{color:#b7adff;border-color:#7c6cf0}.sdetail{min-width:0}.sdetail .mcols{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}.sdetail .mgroup{min-width:0}@media(max-width:1200px){.sdetail .mcols{grid-template-columns:minmax(0,1fr)}}/* SUPPORT_RAIL_20261215: the app's Settings rail, one strategy at a time *//* RAIL_LIVE_DOT_20261216 (DEF-188): a LIVE row's dot.live must not take the top bar's .live{margin-left:auto} */.mhead .switch label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--dim)}
"""

APP_JS = """(function(){
var m=document.querySelector('main[data-live]');var lv=document.getElementById('live');
var last=Date.now(),fails=0,busy=false;
function tick(){if(!lv)return;var s=Math.max(0,Math.round((Date.now()-last)/1000));
lv.classList.toggle('bad',fails>1);lv.lastChild.textContent=fails>1?'Reconnecting\\u2026':'Live \\u00b7 updated '+s+' s ago';}
var auto=null;function typing(){if(auto)return true;var a=document.activeElement;if(a&&m.contains(a)&&/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName))return true;
var n=m.querySelectorAll('input[name=note],.keep input:not([type=hidden]):not([type=checkbox]),.keep textarea');for(var i=0;i<n.length;i++){if(n[i].value!==n[i].defaultValue)return true;}
var k=m.querySelectorAll('.keep input[type=checkbox],.keep input[type=radio]');for(var j=0;j<k.length;j++){if(k[j].checked!==k[j].defaultChecked)return true;}
var s=m.querySelectorAll('.keep select');for(var q=0;q<s.length;q++){var dd=0;for(var o=0;o<s[q].options.length;o++){if(s[q].options[o].defaultSelected){dd=o;break;}}if(s[q].selectedIndex!==dd)return true;}/* SUPPORT_UX2_20261215: a drop-down away from its default is typing too */return false;}/* SUPPORT_REFRESH_FIX_20261215: a default value (Lines 400) is not typing */
function opened(){var r=[],ds=m.querySelectorAll('details[open][data-k]');for(var i=0;i<ds.length;i++)r.push(ds[i].getAttribute('data-k'));return r;}
function reopen(op){for(var i=0;i<op.length;i++){var el=m.querySelector('details[data-k="'+op[i]+'"]');if(el)el.open=true;}}/* SUPPORT_UX2_20261215: a refresh keeps every opened section open */
function purl(){var p=m.querySelector('#pgurl');return p?p.getAttribute('data-url'):location.href;}/* SUPPORT_SAVE_ERR_20261215 */
function tails(){var p=m.querySelectorAll('pre.log[data-tail]');for(var i=0;i<p.length;i++){p[i].scrollTop=p[i].scrollHeight;}}
function fv(f,p){var els=f.querySelectorAll('[name="f.'+p+'"]');if(!els.length)return null;var el=els[0];if(el.type==='checkbox')return el.checked;
if(el.type==='radio'){for(var i=0;i<els.length;i++)if(els[i].checked)return els[i].value;return '';}return el.value;}
function truthy(v){return v===true||(v!==false&&v!==null&&v!==''&&v!=='false'&&v!=='0');}
function ok(f,c){if(c===true)return true;for(var i=0;i<c.length;i++){var a=c[i];
if(a[0]==='or'){var any=false;for(var j=0;j<a[1].length;j++)if(ok(f,a[1][j])){any=true;break;}if(!any)return false;continue;}
var v=fv(f,a[0]);if(v===null)continue;if(a.length>3&&(v===''||v===null))v=a[3];var n=parseFloat(v),r=true;
switch(a[1]){case 'truthy':r=truthy(v);break;case 'falsy':r=!truthy(v);break;case 'eq':r=String(v)===String(a[2]);break;case 'ne':r=String(v)!==String(a[2]);break;
case 'gt':r=n>a[2];break;case 'ge':r=n>=a[2];break;case 'lt':r=n<a[2];break;case 'le':r=n<=a[2];break;}if(!r)return false;}return true;}
function conds(){var fs=m.querySelectorAll('form.mir');for(var k=0;k<fs.length;k++){var f=fs[k];
var w=f.querySelectorAll('[data-when]');for(var i=0;i<w.length;i++)w[i].hidden=!ok(f,JSON.parse(w[i].getAttribute('data-when')));
var d=f.querySelectorAll('[data-dis]');for(var q=0;q<d.length;q++){var off=ok(f,JSON.parse(d[q].getAttribute('data-dis')));var ins=d[q].querySelectorAll('input,select');for(var j=0;j<ins.length;j++)ins[j].disabled=off;}
var mu=f.querySelectorAll('[data-multi]');for(var u=0;u<mu.length;u++){var cb=mu[u].querySelectorAll('input[data-opt]'),on=[];for(var x=0;x<cb.length;x++)if(cb[x].checked)on.push(cb[x].getAttribute('data-opt'));
if(!on.length&&cb.length){cb[0].checked=true;on.push(cb[0].getAttribute('data-opt'));}mu[u].querySelector('input[type=hidden]').value=JSON.stringify(on);}}}/* SUPPORT_ONE2ONE_20261215: the app's show / disable rules, judged live on the form */
function kept(){var o={},e=m.querySelectorAll('[data-keep-scroll]');for(var i=0;i<e.length;i++)o[e[i].getAttribute('data-keep-scroll')]=e[i].scrollTop;return o;}
function rekeep(o){var e=m.querySelectorAll('[data-keep-scroll]');for(var i=0;i<e.length;i++){var v=o[e[i].getAttribute('data-keep-scroll')];if(v)e[i].scrollTop=v;}}/* FLEET_FEED_SCROLL_20261218: a box that scrolls on its own keeps its place across the refresh */
function badge(){var b=m.querySelector('#nbv');if(!b)return;var n=b.getAttribute('data-n');
var all=document.querySelectorAll('.nb');for(var i=0;i<all.length;i++){all[i].textContent=n;all[i].hidden=(n==='0');}}
function poll(){if(!m||busy||document.hidden||typing())return;busy=true;
fetch(purl(),{headers:{'X-Partial':'1'},credentials:'same-origin',cache:'no-store'}).then(function(r){
if(r.redirected||r.url.indexOf('/login')>=0){location.href='/login';return null;}if(!r.ok)throw new Error(r.status);return r.text();
}).then(function(t){if(t===null||auto)return;/* UI_FLEET_20261225: a filter was changed meanwhile, its own page comes next */if(t!==m.getAttribute('data-h')){var op=opened(),ks=kept();m.innerHTML=t;m.setAttribute('data-h',t);reopen(op);rekeep(ks);badge();tails();conds();}
last=Date.now();fails=0;}).catch(function(){fails++;}).then(function(){busy=false;tick();if(again){again=false;poll();}});}
var again=false;document.addEventListener('click',function(ev){var a=ev.target&&ev.target.closest?ev.target.closest('a[data-live-nav]'):null;
if(!a||!m||!m.contains(a)||ev.defaultPrevented||ev.button||ev.metaKey||ev.ctrlKey||ev.shiftKey||ev.altKey||!window.history||!history.replaceState)return;
ev.preventDefault();history.replaceState(null,'',a.getAttribute('href'));if(busy)again=true;else poll();});/* FLEET_STRAT_DETAIL_20261221: open / close a strategy box without leaving the place on the page */
document.addEventListener('change',function(ev){var el=ev.target,f=el&&el.form;if(!f||!f.hasAttribute('data-auto'))return;
clearTimeout(auto);auto=null;var d=f.querySelectorAll('input[type=date]');for(var i=0;i<d.length;i++)if(!/^20\\d\\d-/.test(d[i].value))return;
if(d.length>1&&d[0].value>d[1].value){if(el===d[0])d[1].value=d[0].value;else d[0].value=d[1].value;}/* From after To: the other one goes along */
f.classList.add('wait');auto=setTimeout(function(){f.submit();},el.tagName==='SELECT'?0:700);});
window.addEventListener('pageshow',function(){auto=null;var w=document.querySelector('.filters.wait');if(w)w.classList.remove('wait');});/* UI_FLEET_20261225 (finding 26): a filter applies as it is changed; a tick or a date waits a moment for the next one, a half-typed year is not sent */
if(m){var pu=purl();if(pu!==location.pathname+location.search)history.replaceState(null,'',pu);tails();conds();document.addEventListener('input',conds);document.addEventListener('change',conds);setInterval(poll,%d);setInterval(tick,1000);document.addEventListener('visibilitychange',function(){if(!document.hidden)poll();});}
})();""" % LIVE_POLL_MS

def _ver(text: str) -> str:
    """── FLEET_ASSET_VERSION_20261127 ── (TD-129) a fingerprint of the file: the page asks for app.css?v=<it>, so a
    deploy that changes the look or the script is fetched at once (a new address), and an unchanged one can be cached."""
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


CSS += "".join(f".sr[data-sid={sid}]{{--ac:{ac}}}" for sid, ac in support_schema.ACCENT.items())   # SUPPORT_ONE2ONE_20261215 (DEF-172): the rail accents as stylesheet rules; an inline style="--ac:" is blocked by the CSP (style-src self)
CSS += ".eqc{width:100%;height:auto;display:block}"   # ── FLEET_DAY_ANALYTICS_20261215 ── the Day summary equity curve
# ── FLEET_WEB_HERO_20261218 ── (TD-296) the Fleet page's top (hero_html): figures left, chart right, the strip under them.
# A part of a row carries a left divider; the row is pulled left by one divider and the box clips it, so the part that
# starts a line shows none (as the app). The chart is drawn twice, wide and narrow, so its words stay readable on a phone.
CSS += """
.wh{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 16px 10px}
.mx th{vertical-align:bottom}.mx th.bk{white-space:normal;line-height:1.25;min-width:84px}.side.fl{margin-top:0;grid-template-columns:minmax(0,2.6fr) minmax(0,1fr)}.side-l{display:flex;flex-direction:column;gap:14px;min-width:0}.side-l .att{margin:0}
.wh{display:flex;flex-direction:column;gap:8px}.wh-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}
.wh-row .wh-ticks{margin-left:auto}
.wh-lab{display:flex;gap:8px;align-items:center;color:var(--dim);font-size:12.5px}
.wh-live{border:1px solid var(--fg);color:var(--fg);border-radius:4px;padding:0 5px;font:700 10.5px var(--disp);letter-spacing:.08em}
.wh-big{font-size:42px;line-height:1;font-weight:750;letter-spacing:-1.5px;white-space:nowrap;font-variant-numeric:tabular-nums}
.wh-split{overflow:hidden}.wh-split>div{display:flex;flex-wrap:wrap;align-items:baseline;row-gap:4px;margin-left:-11px;font-size:14px;line-height:24px}
.wh-split .p{display:inline-flex;gap:5px;align-items:baseline;white-space:nowrap;margin-left:5px;padding-left:5px;border-left:1px solid var(--line)}
.wh-split small{font-size:9.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);font-weight:600}
.wh-split i{font-style:normal;font-size:13px}.wh-split b{font-weight:700;font-variant-numeric:tabular-nums}
.wh-split .g{color:var(--dim)}.wh-split .g2{color:var(--mut)}
.wh-ticks,.wh-ms{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.wh-t,.wh-m{display:inline-flex;gap:6px;align-items:center;border:1px solid var(--line2);border-radius:4px;padding:4px 7px;
background:var(--panel2);color:var(--fg);font-size:12.5px;white-space:nowrap}
/* ── SENSEX_TICKER_20261230 ── (TD-429) three tickers: equal boxes, the name over its price, so they stay on one row */
.wh-ticks{display:grid;grid-template-columns:repeat(3,1fr)}.wh-t{display:grid;grid-template-columns:auto auto;justify-content:start;align-items:baseline;gap:0 6px;line-height:17px;padding:3px 9px}
.wh-t .nm{grid-column:1/-1;display:flex;gap:5px;align-items:center;color:var(--dim);font-size:11px}
.wh-t:hover,.wh-m:hover{text-decoration:none;border-color:var(--acc)}
.wh-t.on,.wh-m.on{background:var(--panel3);border-color:var(--mag);box-shadow:inset 0 -2px 0 var(--mag)}
.wh-m.off{opacity:.45;cursor:default}.wh-t b,.wh-m b{font-weight:650}.wh-t .n,.wh-m .n{font-variant-numeric:tabular-nums}
.wh-add{color:var(--dim);font-size:12px}
.wh-c{width:100%;height:auto;display:block;overflow:visible}.wh-c.nar{display:none}
.wh-empty{border:1px dashed var(--line);border-radius:10px;color:var(--dim);padding:44px 14px;text-align:center}
.wh-strip{overflow:hidden;border-top:1px solid var(--line);margin-top:2px}
.wh-strip>div{display:flex;flex-wrap:wrap;row-gap:8px;padding-top:8px;margin-left:-15px}
.ws{flex:1 1 170px;min-width:0;padding:0 14px;border-left:1px solid var(--line);color:var(--fg);display:flex;flex-wrap:wrap;align-items:baseline;column-gap:8px}a.ws:hover{text-decoration:none}
.ws small{flex:1 0 100%;color:var(--cyan);font-size:10.5px;letter-spacing:.08em;text-transform:uppercase}
.ws .v{font-size:17px;font-weight:750;white-space:nowrap;font-variant-numeric:tabular-nums}.ws .s{color:var(--dim);font-size:11.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
@media (max-width:700px){.wh{padding:12px}.wh-big{font-size:40px;letter-spacing:-1px}.wh-c.wide{display:none}.wh-c.nar{display:block}
.wh-row .wh-ticks{margin-left:0;width:100%;grid-template-columns:repeat(3,minmax(0,1fr))}.wh-t{padding:5px 7px;min-height:44px;grid-template-columns:auto;align-content:center;box-sizing:border-box}.ws{flex:1 1 40%}}
/* ── FLEET_STRAT_DETAIL_20261221 ── (TD-311) a strategy's box opens its legs under the machine's row */
.mx td a.cx{display:block;color:inherit;text-decoration:none;margin:-7px -9px;padding:7px 9px;border-radius:9px}
.mx td.sel{outline:2px solid var(--fg);outline-offset:-1px;position:relative}
.mx td.sel::after{content:"";position:absolute;left:50%;bottom:-9px;margin-left:-7px;border:7px solid transparent;border-top-color:var(--fg);border-bottom:0}
.mx tr.xp>td{padding:4px 0 2px;text-align:left;white-space:normal;border-radius:0}
.xd{background:var(--panel2);border:1px solid var(--line2);border-radius:10px;padding:12px 14px 10px;margin:4px 0 6px;text-align:left;white-space:normal}
.xh{display:flex;align-items:baseline;gap:6px 14px;flex-wrap:wrap;margin-bottom:8px}
.xh b.n{font-size:15px;font-weight:700;color:var(--fg)}
.xh .f{font-size:12.5px;color:var(--dim)}.xh .f b{font-weight:650;font-size:13.5px;color:var(--fg)}
.xh .r{margin-left:auto;display:flex;gap:14px;font-size:12px}.xh .r a{color:var(--dim)}
.xs{display:flex;align-items:center;flex-wrap:wrap;gap:6px 12px;font-size:12.5px;color:var(--mut);margin:0 0 10px;padding:8px 10px;background:rgba(255,255,255,.04);border-radius:8px}
.xs .xb{flex:1 1 160px;min-width:120px}
.xb{display:block;width:100%;height:14px}
.xb-g{fill:rgba(57,255,140,.5)}.xb-m{fill:rgba(255,255,255,.16)}.xb-r{fill:rgba(255,77,109,.6)}.xb-p{fill:var(--fg)}.xb-e{fill:var(--dim)}
.xd .xt{border-collapse:collapse;border-spacing:0;width:100%}
.xd .xt th{font-size:11px;color:var(--dim);font-weight:500;padding:3px 8px;text-align:right;letter-spacing:.03em;white-space:nowrap}
.xd .xt td{padding:7px 8px;border-radius:0;border-top:1px solid var(--line);font-size:13.5px;font-weight:400;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;color:var(--fg)}
.xd .xt td.pos{color:var(--up)}.xd .xt td.neg{color:var(--dn)}
.xd .xt th:first-child,.xd .xt td:first-child{text-align:left;padding-left:2px}
.xd .xt td small{display:inline;margin-left:6px;font-size:11px;color:var(--dim);font-weight:400}
.xd .xt th.w,.xd .xt td.w{width:30%;padding-left:18px;text-align:left}.xd .xt td.w small{display:block;margin:2px 0 0}
.xd .xt td.w small.tr{white-space:normal}.xd .xt td.w small.tr b{color:var(--fg);font-weight:650}.xd .xt td.w small.tr.on b{color:var(--up)}
.sd{font-size:10.5px;font-weight:700;border-radius:4px;padding:1px 5px;margin-right:7px}
.sd.s{background:rgba(255,77,109,.2);color:var(--dn)}.sd.b{background:rgba(57,255,140,.16);color:var(--up)}
.xc{margin-top:10px}.xc h5{margin:0 0 2px;font-size:11px;font-weight:500;letter-spacing:.06em;color:var(--dim)}
.xd .xc .xt td{font-size:12.5px;color:var(--mut);padding:5px 8px}.xd .xc .xt td:first-child{padding-left:2px}
.xf{font-size:11px;color:var(--faint);margin:8px 0 0}
.xw{font-size:12.5px;color:var(--amb);background:rgba(255,210,63,.08);border:1px solid rgba(255,210,63,.28);border-radius:8px;padding:7px 10px;margin:0 0 10px}
.mrow .cells a.cx{color:inherit;text-decoration:none;border-radius:8px;padding:4px 8px;font-size:12px;font-variant-numeric:tabular-nums}
.mrow .cells a.cx.sel{outline:2px solid var(--fg);outline-offset:-1px}
.mrow .xd{margin:10px 0 0;padding:10px 10px 8px}
.mrow .xd .xt,.mrow .xd .xt tbody,.mrow .xd .xt tr{display:block}
.mrow .xd .xt tr:first-child:not(:only-child){display:none}
.mrow .xd .xc .xt tr:first-child{display:block}
.mrow .xd .xt tr{border-top:1px solid var(--line);padding:6px 0}
.mrow .xd .xt td{display:inline-block;border:0;padding:1px 12px 1px 0;font-size:13px;text-align:left}
.mrow .xd .xt td:first-child,.mrow .xd .xt td.w{display:block;width:auto;padding:0 0 2px}
.mrow .xd .xt td.na{display:none}
.mrow .xd .xt td[data-l]::before{content:attr(data-l) " ";color:var(--dim);font-size:11px}
@media (max-width:1100px){.side.fl{grid-template-columns:1fr}.side.fl>.box>.feed{contain:none;max-height:480px}}
"""
# ── UI_FLEET_20261225 ── (TD-358, finding 11) grey = a figure from before the machine stopped reporting; the amber line says from when
CSS += """
.h-old{background:rgba(143,127,194,.14);color:var(--dim)}.mx td.h-old small,.cells .h-old small,.mrow .cells a.cx.h-old{color:var(--dim)}
.old .pos,.old .neg,.xd.old .xt td.pos,.xd.old .xt td.neg,.xd.old .xh .f b{color:var(--dim)}
.oldline{color:var(--amb);font-size:13px;margin:0}.wh-row .oldline{flex:1 0 100%}.kgrid+.oldline{margin-top:10px}
@media (max-width:700px){.wh-row .wh-ticks{order:2}}
"""
# ── UI_FLEET_20261225 ── (TD-358, finding 24) on the phone what needs you comes first, one button a line, thumb-sized; Log out is in the
# top bar at every width (a narrow bar drops the words "Live · updated …" and the user's name first, the dot stays)
CSS += """
.att-ok{margin:0;color:var(--dim);font-size:13px}.pos,.neg,.nw{white-space:nowrap}
@media (max-width:1180px){.top .who span,.top .live span{display:none}.top .live{margin-right:4px}}
@media (max-width:1060px){.top{gap:10px;padding:10px 14px}.top .nav a{padding:6px 7px;font-size:13px}.top .who,.top .sndw{margin-left:4px}}
@media (min-width:701px) and (max-width:900px),(max-width:359px){.top .logo{font-size:0;gap:0}}
@media (max-width:700px){.side-l .att,.side-l .att-ok{order:-1}.att .row{flex-wrap:nowrap;align-items:flex-start}
.att .row .t{flex:1 1 0;overflow-wrap:anywhere}.att .row time{order:-1;min-width:36px;padding-top:2px}.att .row .ic{display:none}
.att .row button,.att .row .btn{min-height:44px;display:inline-flex;align-items:center}.top .who button,.top .snd{min-height:44px}.top .snd{min-width:44px}
.top{padding:6px 12px}}
.filters.wait~*{opacity:.5}
.gotall{margin:0 0 12px}.gotall>summary{list-style:none;cursor:pointer}.gotall>summary::-webkit-details-marker{display:none}
.gotall form{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;margin-top:8px;color:var(--mut);font-size:13.5px}
@media (max-width:700px){.filters .chk{min-height:32px;padding-bottom:0}.filters .chk input{width:auto}.gotall>summary,.gotall button,.tbl form.inline button{min-height:44px;display:inline-flex;align-items:center}}
"""
# ── UI_FLEET_20261225 ── (TD-358, finding 25) positions and trades: on the phone a card for each leg, its contract and result first, a small
# word before each figure (data-l); a health check's points
CSS += """
.tbl .c{white-space:nowrap}.tbl td small{color:var(--dim)}
.hps{list-style:none;margin:8px 0 4px;padding:0;display:grid;gap:7px}.hp{display:flex;gap:10px;font-size:14px;line-height:20px;color:var(--mut)}
.hp b{flex:none;width:14px;text-align:center}.hp span{min-width:0;overflow-wrap:anywhere}.hp.ok b{color:var(--up)}.hp.bad b{color:var(--dn)}.hp.bad{color:var(--fg)}
.rbox .kv span{min-width:0;overflow-wrap:anywhere}
@media (max-width:700px){.tbl.legs table,.tbl.legs tbody{display:block}.tbl.legs tr:first-child{display:none}
.tbl.legs tr{display:flex;flex-wrap:wrap;gap:3px 14px;padding:10px 12px;border-bottom:1px solid var(--line)}.tbl.legs tr:last-child{border-bottom:0}
.tbl.legs td{border:0;padding:0}.tbl.legs td:empty{display:none}.tbl.legs .c{order:-2;flex:1 1 60%;font-weight:650}.tbl.legs .pl{order:-1;margin-left:auto}
.tbl.legs td[data-l]::before{content:attr(data-l) " ";color:var(--dim);font-size:12px}}
"""
# ── STOCK_SCREENER_20261231 ── (TD-434) the two lists of the Screener page; eight entries in the phone's bottom bar
CSS += """
.scr{margin-bottom:14px}.scr>p{margin:0;padding:0 14px 10px;color:var(--dim);font-size:13px;line-height:19px;max-width:110ch}
.scr td small{display:block;color:var(--dim);font-size:12px}.scr .off td,.scr .off td b,.scr .off td a{color:var(--dim)}.scr td{font-variant-numeric:tabular-nums}
.scr-n{margin:0 0 12px}.scr-n p{margin:0 0 4px;color:var(--amb);font-size:13px}
@media (max-width:700px){.tabs a{min-width:0;flex:1 1 0;font-size:11px;letter-spacing:-.02em}.scr .tbl.legs .r{text-align:left}.scr .tbl.legs .pl{text-align:right}
.scr .tbl.legs td[data-l] small{display:inline;margin-left:5px}}
"""
CSS += sounds.WEB_CSS       # ── FLEET_SOUNDS_20261217 ── (TD-265) the ♪ button, its panel and what it played
APP_JS += sounds.web_js()   # ── FLEET_SOUNDS_20261217 ── the player (added after APP_JS's %-formatting)
CSS_VER = _ver(CSS)
JS_VER = _ver(APP_JS)
CSS_URL = f"/static/app.css?v={CSS_VER}"
JS_URL = f"/static/app.js?v={JS_VER}"

NAV = [("/", "Fleet", "▦"), ("/alerts", "Alerts", "⚠"), ("/trades", "Trades", "☰"), ("/timeline", "Timeline", "◷"),
       ("/day", "Day summary", "▤"), ("/support", "Support", "✚"),
       ("/screener", "Screener", "◎"),   # ── STOCK_SCREENER_20261231 ──
       ("/health", "Health", "♥")]   # ── SUPPORT_UX_20261215 ── ── LOG_AGENT_20261215 ── Health


def layout(title: str, body: str, user: Optional[Dict[str, Any]], active: str = "", live: bool = False,
           badge: int = 0, partial: bool = False) -> str:
    """A whole page, or (partial=True, the live refresh) just what goes inside <main>."""
    marker = f'<i id="nbv" hidden data-n="{int(badge)}"></i>'
    if partial:
        return body + marker
    nb = f'<span class="nb"{"" if badge else " hidden"}>{int(badge)}</span>'
    nav = tabs = who = live_html = script = snd = ""
    if user:
        nav = '<nav class="nav">' + "".join(
            f'<a href="{h}"{" class=on" if h == active else ""}>{t}{nb if h == "/alerts" else ""}</a>' for h, t, _ in NAV) + "</nav>"
        tabs = '<nav class="tabs">' + "".join(
            f'<a href="{h}"{" class=on" if h == active else ""}><i>{ic}</i>{t.split()[0]}{nb if h == "/alerts" else ""}</a>'
            for h, t, ic in NAV) + "</nav>"
        who = (f'<form class="who" method="post" action="/logout"><input type="hidden" name="csrf" value="{e(user["csrf"])}">'
               f'<span>{e(user["username"])}</span><button>Log out</button></form>')
        script = f'<script src="{JS_URL}" defer></script>'
        snd = sounds.panel_html()   # ── FLEET_SOUNDS_20261217 ── every signed-in page, viewer or admin
    if live:
        live_html = '<div class="live" id="live"><b></b><span>Live</span></div>'
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<meta name="theme-color" content="#0e0828"><title>{e(title)} · Fleet Monitor</title>'
            f'<link rel="stylesheet" href="{CSS_URL}">{script}</head><body>'
            f'<header class="top"><a class="logo" href="/"><i></i>Fleet Monitor</a>{nav}{live_html}{snd}{who}</header>'
            f'<main{" data-live" if live else ""}>{body}{marker}</main>{tabs}</body></html>')


def login_page(error: str = "") -> str:
    err = f'<p class="err">{e(error)}</p>' if error else ""
    body = ('<form class="login" method="post" action="/login"><div class="brand"><i></i>SCALP FLEET MONITOR</div>'
            '<h2>Sign in</h2><p class="muted small">Username, password, and the 6-digit code from your authenticator app.</p>'
            f'{err}<label>Username</label><input name="username" autocomplete="username" required autofocus>'
            '<label>Password</label><input name="password" type="password" autocomplete="current-password" required>'
            '<label>Authenticator code</label><input name="code" inputmode="numeric" autocomplete="one-time-code"'
            ' pattern="[0-9 ]{6,7}" required><button class="p">Sign in</button></form>')
    return layout("Sign in", body, None)


def _kpi(label: str, value: str, sub: str = "", cls: str = "") -> str:
    return (f'<div class="k {cls}"><small>{e(label)}</small><div class="v">{value}</div>'
            + (f'<div class="s">{sub}</div>' if sub else "") + "</div>")


def booked_net(t: Dict[str, Any]) -> Optional[float]:
    """── FLEET_MTM_AND_SUMMARY_20261127 ── the app's "Net after charges": realised (booked) P&L minus charges."""
    try:
        return float(t.get("realised") or 0) - float(t.get("charges") or 0)
    except Exception:
        return None


def out_of_date(ver: Optional[str], minimum: Optional[str]) -> bool:
    """── FLEET_OUTDATED_WIDE_20261130 ── (TD-138) True when the app's version is older than the newest one, compared as
    the app's own update check does (dotted numbers, padded); False when either is unknown or unreadable."""
    try:
        def parts(v):
            return [int(re.match(r"\d+", x).group()) for x in str(v).strip().lstrip("vV").split(".")]   # junk → error → False
        if not ver or not minimum:
            return False
        a, b = parts(ver), parts(minimum)
        n = max(len(a), len(b))
        return a + [0] * (n - len(a)) < b + [0] * (n - len(b))
    except Exception:
        return False


def update_tag(ver: Optional[str], minimum: Optional[str], key: str = "") -> str:
    """── FLEET_OUTDATED_WIDE_20261130 ── the amber "Update" tag on a machine that runs an old version.
    ── REMOTE_UPDATE_20261216 ── (TD-255) "Update available · v<Min App Ver>", a link to the machine's Support → Actions."""
    if not out_of_date(ver, minimum):
        return ""
    tag = (f'<span class="tag t-warn" title="runs v{e(ver)}; Min App Ver (License Admin) is v{e(minimum)}">'
           f'Update available · v{e(minimum)}</span>')
    return f'<a href="/machine/{e(key)}/support?tab=actions">{tag}</a>' if key else tag


def kite_chip(b: Optional[Dict[str, Any]], now: float) -> str:
    """── KITE_STATUS_PORTAL_20261127 ── (TD-112) the machine's Kite session from its last snapshot.
    None = no fresh answer (outside 08:30–15:45, or an app older than v12.0.26)."""
    if not isinstance(b, dict):
        return ""
    when = f' title="checked {hms(b.get("checked_at"))} IST"'
    if b.get("trade_ready"):
        return f'<span class="badge b-ok"{when}>Kite ✓</span>'
    if b.get("logged_in"):
        return f'<span class="badge b-warn"{when}>Kite: trading off</span>'
    return f'<span class="badge b-bad"{when}>Kite: NOT logged in</span>'


def spark(points: List[float], w: int = 120, h: int = 32, cls: str = "pos", fill: bool = True) -> str:
    """Inline SVG line (presentation attributes only: allowed by the CSP)."""
    color = {"pos": "#39ff8c", "neg": "#ff4d6d"}.get(cls, "#a493d6")   # ── FLEET_PORTAL_ARCADE_20261127 ──
    pts = [float(p) for p in points][-400:]
    if len(pts) < 2:
        pts = (pts or [0.0]) * 2
    lo, hi = min(pts + [0.0]), max(pts + [0.0])
    rng = (hi - lo) or 1.0
    xy = [(i / (len(pts) - 1) * w, h - (p - lo) / rng * (h - 4) - 2) for i, p in enumerate(pts)]
    d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    z = h - (0 - lo) / rng * (h - 4) - 2
    area = f'<path d="{d} L{w},{h} L0,{h} Z" fill="{color}" fill-opacity="0.12"/>' if fill else ""
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" preserveAspectRatio="none" aria-hidden="true">{area}'
            f'<line x1="0" x2="{w}" y1="{z:.1f}" y2="{z:.1f}" stroke="{color}" stroke-opacity="0.25" stroke-dasharray="2 3"/>'
            f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/></svg>')


def _heat(v: float) -> str:
    a = abs(v)
    lvl = 0 if round(v) == 0 else 1 if a < 1000 else 2 if a < 3000 else 3 if a < 7000 else 4
    return "h-0" if lvl == 0 else f'h-{"p" if v > 0 else "n"}{lvl}'


def _series(points: Iterable[tuple]) -> List[float]:
    return [float(g) for _, g in points]


def _fleet_series(series: Dict[str, List[tuple]], keys: Iterable[str]) -> List[float]:
    """Sum of the machines' per-minute MTM, each carried forward from its last point."""
    return [v for _, v in _fleet_path(series, keys)]   # ── FLEET_WEB_HERO_20261218 ── the same sum, with its minutes


def _fleet_path(series: Dict[str, List[tuple]], keys: Iterable[str]) -> List[tuple]:
    """── FLEET_WEB_HERO_20261218 ── [(minute, fleet MTM)]: the machines' per-minute MTM added up, each carried forward
    from its last point."""
    keys = [k for k in keys if series.get(k)]
    minutes = sorted({m for k in keys for m, _ in series[k]})
    last = {k: 0.0 for k in keys}
    by = {k: dict(series[k]) for k in keys}
    out = []
    for m in minutes:
        for k in keys:
            if m in by[k]:
                last[k] = by[k][m]
        out.append((m, sum(last.values())))
    return out


# ── FLEET_ADMIN_IN_LICENSE_20261130 ── (TD-136) the portal has no admin controls: approving machines, Remove / Add back, the channel
# switch and Pause live on the License Admin page (:8443/admin/ui) only. (fleet_lists / _pending_row removed.)


KIND_ICON = {"CRITICAL": "🚨", "ORDER_REJECTED": "🚫", "SYSTEM_ALERT": "⚠️", "TRADE_ENTRY": "➕", "GROUP_ENTRY": "➕",
             "TRADE_EXIT": "✅", "GROUP_EXIT": "✅"}


def _ev_icon(r: Dict[str, Any]) -> str:
    if r.get("kind") in ("TRADE_EXIT", "GROUP_EXIT"):
        try:
            pnl = json.loads(r.get("data") or "{}").get("pnl")
            if isinstance(pnl, (int, float)) and pnl < 0:
                return "❌"
        except Exception:
            pass
    return KIND_ICON.get(r.get("kind"), "•")


def _feed(rows, labels, title_link: str = '<a href="/timeline">Timeline →</a>', head: str = "LIVE FEED") -> str:
    items = "".join(f'<div class="ev"><time>{hm(r["ts"])}</time><span class="i">{_ev_icon(r)}</span>'
                    f'<span class="t"><b>{e(labels.get(r["device_key"], r["device_key"][:8]))}</b> {e(strategies.say(r.get("summary")))}</span></div>'   # ── UI_FLEET_20261225 ── code names
                    for r in rows)
    return (f'<div class="box"><h4>{head} {title_link}</h4><div class="feed" data-keep-scroll="feed">'
            + (items or '<p class="muted small">Nothing yet today.</p>') + '</div></div>')


def _machine_facts(d, s, today, now):
    data = (s or {}).get("data") or {}
    is_today = (s or {}).get("day") == today
    tot = (data.get("totals") or {}) if is_today else {}
    rows = [r for r in (data.get("rows") or []) if is_today and r.get("state") != "IDLE"]
    broker = data.get("broker") if is_today else None
    return data, is_today, tot, rows, broker


KITE_ATTN_FROM = 8 * 60 + 30   # ── KITE_ATTN_HOURS_20261218 ── IST minute of day


def kite_attention_due(data, now: float) -> bool:
    """── KITE_ATTN_HOURS_20261218 ── (TD-283, DEF-220) "Kite not logged in / trading off" goes on Needs attention only
    from 08:30 IST on a trading day: Kite ends every session overnight, so before that it is normal, not a
    problem (Anbu, 18 Dec: the item showed at 04:30). Trading day = the app's own NSE calendar, sent in its
    snapshot as `trading_day`; an app too old to send it → Monday to Friday. The machine card's Kite chip
    still shows the state at any hour."""
    d = datetime.fromtimestamp(float(now), IST)
    if d.hour * 60 + d.minute < KITE_ATTN_FROM:
        return False
    td = (data or {}).get("trading_day")
    return d.weekday() < 5 if td is None else bool(td)


# ── FLEET_WEB_HERO_20261218 ── (TD-296) the Fleet page's top, as the app's (TD-294, option A): the fleet MTM as the big
# number, Closed / Open / From high, the NIFTY / BANKNIFTY tickers, the day's chart (the app's CalmChart, drawn here as
# SVG: the page allows no inline script or style), machines added to the chart on request, and the four other figures
# in a strip. The chart's choices live in the page address (m = a machine, ix = the index lines), so the live refresh,
# which asks for the same address, keeps them; nothing is kept in the browser.
HERO_OPEN, HERO_CLOSE = 555, 930                                   # 09:15 … 15:30 IST
INDEX_COLOR = {"NIFTY": "#5FA8D3", "BANKNIFTY": "#D9A441", "SENSEX": "#C678DD"}   # the app's (CalmHero INDEX_COLOR)   # ── SENSEX_TICKER_20261230 ── ui-ok: a chart line, as the two beside it
MACHINE_COLORS = ("#9B8AFB", "#2DD4BF", "#FB923C", "#94A3B8", "#F472B6")   # the app's (FleetHero MACHINE_COLORS)
C_UP, C_DOWN, C_LINE, C_MUTED, C_PANEL = "#39ff8c", "#ff4d6d", "#3b2a6e", "#a493d6", "#160c3a"


def _index_px(v: Any) -> str:   # ── TWICE_NAMED_20270102 ── (DEF-498) was _px too: the prices' _px further down had replaced it
    """An index price as the app's ticker prints it: Indian grouping, two decimals (25,744.68)."""
    x = round(float(v), 2)
    whole, frac = f"{abs(x):.2f}".split(".")
    return ("−" if x < 0 else "") + inr(int(whole), False).replace("₹", "") + "." + frac


def _pct(v: float) -> str:
    return f'{"+" if v >= 0 else "−"}{abs(v):.2f}%'


def _hm_min(m: int) -> str:
    return f"{int(m) // 60:02d}:{int(m) % 60:02d}"


def hero_picks(m_values: Optional[Iterable[str]], ix_value: Optional[str], devs,
               x_values: Optional[Iterable[str]] = None) -> Dict[str, List[str]]:   # ── FLEET_STRAT_DETAIL_20261221 ── x: the open strategy boxes
    """What the chart shows, from the page address: m = a machine's own line (repeatable; only a machine in the fleet
    counts), ix = the index lines, comma-separated ("none" = no index line). Nothing given = no machine and NIFTY,
    as the app starts."""
    keys = {d["key"] for d in devs}
    m: List[str] = []
    for k in m_values or []:
        if k in keys and k not in m:
            m.append(k)
    if ix_value is None:
        ix = ["NIFTY"]
    else:
        want = {p.strip().upper() for p in str(ix_value).split(",")}
        ix = [x for x in INDEX_COLOR if x in want]
    return {"m": m[:20], "ix": ix, "x": x_picks(x_values, devs)}


def _picks_href(m: List[str], ix: List[str], x: Iterable[str] = ()) -> str:
    q = [("m", k) for k in m]
    if ix != ["NIFTY"]:
        q.append(("ix", ",".join(ix) or "none"))
    q += [("x", v) for v in x]   # ── FLEET_STRAT_DETAIL_20261221 ── a chart choice keeps the open strategy boxes, and the other way round
    return "/?" + urlencode(q) if q else "/"


def _toggled(items: List[str], item: str, order: List[str]) -> List[str]:
    on = set(items) ^ {item}
    return [x for x in order if x in on]


def _swatch(color: str, dash: bool = False) -> str:
    da = ' stroke-dasharray="4 3"' if dash else ""
    return (f'<svg width="16" height="4" viewBox="0 0 16 4" aria-hidden="true"><line x1="0" x2="16" y1="2" y2="2" '
            f'stroke="{color}" stroke-width="2.5"{da}/></svg>')


def hero_chart(lines, overlays, now_min: int, w: int = 1000, h: int = 240, compact: bool = False, cls: str = "wide") -> str:
    """The app's CalmChart as one SVG: the day from 09:15 to now (a young session is not a short line in an empty box);
    the fleet's line solid in its sign colour, a picked machine's thinner in its own colour; an index dashed, as % from
    yesterday's close on its own scale on the right; a dot at each line's end and, with more than one line, its name
    there (the highest above its dot, the rest stacked below). "" when there is nothing to draw."""
    drawn = [ln for ln in lines if ln.get("path")]
    ovs = [dict(o, pct=[(m, (p - o["prev"]) / o["prev"] * 100) for m, p in o["path"]])
           for o in overlays if o.get("prev") and len(o.get("path") or []) > 1]
    if not drawn and not ovs:
        return ""
    x0, last = HERO_OPEN, HERO_OPEN
    for p in [ln["path"] for ln in drawn] + [o["path"] for o in ovs]:
        last = max(last, p[-1][0])
    x1 = min(HERO_CLOSE, max(last, min(now_min, HERO_CLOSE), HERO_OPEN + 15))
    vals = [v for ln in drawn for _, v in ln["path"]] + [0.0]
    a, b = min(vals), max(vals)
    pad = (b - a or 1000) * 0.1
    lo, hi = a - pad, b + pad
    pv = [v for o in ovs for _, v in o["pct"]] + [0.0]
    pa, pb = min(pv), max(pv)
    ppad = max(0.05, (pb - pa) * 0.12)
    plo, phi = pa - ppad, pb + ppad
    right = (44 if compact else 54) if ovs else 0
    pw, axis, fs = w - right, 24, 11 if compact else 12

    def X(m):
        return (m - x0) / max(1, x1 - x0) * pw

    def Y(v):
        return 6 + (h - 12) * (hi - v) / ((hi - lo) or 1)

    def YP(v):
        return 6 + (h - 12) * (phi - v) / ((phi - plo) or 1)

    def d(path, y=Y):
        pts = [(m, v) for m, v in path if x0 <= m <= x1]
        return " ".join(f'{"L" if i else "M"}{X(m):.1f},{y(v):.1f}' for i, (m, v) in enumerate(pts))

    aria = ", ".join([f'{ln["label"]} {inr(ln["path"][-1][1])}' for ln in drawn]
                     + [f'{o["label"]} {_pct(o["pct"][-1][1])} from yesterday\'s close' for o in ovs])
    out = [f'<svg class="wh-c {cls}" viewBox="0 0 {w} {h + axis}" role="img" data-chart="{cls}" '
           f'aria-label="{e(f"MTM today, {_hm_min(x0)} to {_hm_min(x1)}: {aria}")}">']
    if drawn:
        out.append(f'<line x1="0" x2="{pw}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="{C_LINE}" stroke-width="1"/>')
    for o in ovs:
        out.append(f'<path data-overlay="{e(o["key"])}" d="{d(o["pct"], YP)}" fill="none" stroke="{o["color"]}" '
                   'stroke-width="1.5" stroke-dasharray="5 4" stroke-opacity="0.9"/>')
    for ln in drawn:
        if not ln.get("primary"):
            out.append(f'<path data-line="{e(ln["key"])}" d="{d(ln["path"])}" fill="none" stroke="{ln["color"]}" '
                       'stroke-width="1.75" stroke-linejoin="round"/>')
    for ln in drawn:
        if ln.get("primary"):
            out.append(f'<path data-line="{e(ln["key"])}" d="{d(ln["path"])}" fill="none" stroke="{ln["color"]}" '
                       'stroke-width="2.5" stroke-linejoin="round"/>')
    order = sorted(drawn, key=lambda ln: (Y(ln["path"][-1][1]), 0 if ln.get("primary") else 1))
    for rank, ln in enumerate(order):
        m, v = ln["path"][-1]
        cx, cy = X(min(m, x1)), Y(v)
        if ln.get("primary"):
            out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.5" fill="{ln["color"]}"/>')
        else:
            out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="{C_PANEL}" stroke="{ln["color"]}" stroke-width="2"/>')
        if len(drawn) > 1:
            ly = max(fs, min(h - 2, cy - 10 if rank == 0 else cy + 18 + (rank - 1) * 15))
            col = ln["color"] if ln.get("primary") else ln.get("label_color", C_MUTED)
            out.append(f'<text data-end-label="{e(ln["key"])}" x="{pw - 14}" y="{ly:.1f}" text-anchor="end" fill="{col}" '
                       f'font-size="{fs}">{e(ln["label"])}</text>')
    if ovs:   # top of the scale, 0 % (yesterday's close), the bottom when the index is below it: never two labels on one another
        rng = phi - plo
        top, bot = phi - rng * 0.06, plo + rng * 0.06
        ticks = [top]
        if plo < 0 < phi and abs(top) > rng * 0.15:
            ticks.append(0.0)
        if bot < -0.05 and abs(bot) > rng * 0.15 and abs(bot - top) > rng * 0.15:
            ticks.append(bot)
        for v in ticks:
            t = "0%" if abs(v) < 0.005 else re.sub(r"(\.\d)\d%", r"\1%", _pct(v))
            out.append(f'<text x="{w - 2}" y="{YP(v) + 4:.1f}" text-anchor="end" fill="{ovs[0]["color"]}" font-size="{fs - 1}">{t}</text>')
    tks = [x0, round(x0 + (x1 - x0) / 3), round(x0 + 2 * (x1 - x0) / 3), x1]
    for i, m in enumerate(tks):
        txt = (_hm_min(HERO_CLOSE) if m >= HERO_CLOSE else f"Now {_hm_min(m)}") if i == 3 else _hm_min(m)
        anchor = "start" if i == 0 else "end" if i == 3 else "middle"
        out.append(f'<text x="{X(m):.1f}" y="{h + axis - 6}" text-anchor="{anchor}" fill="{C_MUTED}" font-size="{fs}">{txt}</text>')
    return "".join(out) + "</svg>"


def hero_html(devs, series, indices, picks, now: float, mtm: float, real: Optional[float], unreal: Optional[float],
              mach_mtm: Dict[str, Any], strip: str,
              scope: Optional[Dict[str, Any]] = None) -> str:   # ── UI_FLEET_20261225 ── fleet_scope(): who reports, whose figures are old
    """The Fleet page's top (see HERO_OPEN): the figures and tickers in one row, the machine chips, the chart across,
    the strip under it. `real` / `unreal` = the fleet's closed and open P&L, None when they do not add up to `mtm`."""
    picks = picks or {"m": [], "ix": ["NIFTY"]}
    indices = indices or {}
    dt_now = datetime.fromtimestamp(float(now), IST)
    now_min = dt_now.hour * 60 + dt_now.minute
    machines = sorted(devs, key=lambda d: (str(d.get("label") or "").lower(), str(d["key"])))
    order = [d["key"] for d in machines]
    color = {k: MACHINE_COLORS[i % len(MACHINE_COLORS)] for i, k in enumerate(order)}
    can_pick = len(machines) > 1   # with one machine its line is the fleet's
    fpath = _fleet_path(series, order)
    lines = [{"key": "fleet", "label": "Fleet", "path": fpath, "color": C_DOWN if round(mtm) < 0 else C_UP, "primary": True}]
    for k in picks["m"]:
        if can_pick and len(series.get(k) or []) > 1:
            lab = next(d["label"] for d in machines if d["key"] == k)
            lines.append({"key": "m:" + k, "label": lab, "path": list(series[k]), "color": color[k], "label_color": color[k]})
    ovs = [{"key": n, "label": n, "color": INDEX_COLOR[n], "prev": indices[n].get("prev_close"), "path": indices[n].get("path") or []}
           for n in picks["ix"] if n in indices]

    scope = scope or fleet_scope(devs, {}, now)   # ── UI_FLEET_20261225 ── (TD-358, finding 11) was "all N machines" whoever reported
    label = f'Fleet MTM today · {scope["text"]}'
    parts = []
    if real is not None and round(real):
        parts.append(("closed", "Closed", "pos" if real > 0 else "neg", "▲" if real > 0 else "▼", inr(abs(real), False),
                      f'Closed trades {"made" if real > 0 else "lost"} {inr(abs(real), False)}, before charges'))
    if unreal is not None and round(unreal):
        parts.append(("open", "Open", "pos" if unreal > 0 else "neg", "▲" if unreal > 0 else "▼", inr(abs(unreal), False),
                      f'Open positions are {"up" if unreal > 0 else "down"} {inr(abs(unreal), False)}'))
    if fpath:
        off = max([v for _, v in fpath] + [mtm]) - mtm
        parts.append(("high", "From high", "g", "▼", inr(off, False), f"{inr(off, False)} below today's high") if off > 0.5
                     else ("high", "At today's high", "g", "", "", "At today's high"))
    split = ""
    if parts:
        split = ('<div class="wh-split"><div data-testid="fleet-hero-split">' + "".join(
            f'<span class="p" data-part="{pid}" title="{e(tt)}"><small>{k}</small>'
            + (f'<i class="{c}">{ar}</i><b class="{"g2" if c == "g" else c}">{v}</b>' if v else "") + "</span>"
            for pid, k, c, ar, v, tt in parts) + "</div></div>")
    ticks = []
    for name in INDEX_COLOR:
        ix = indices.get(name) or {}
        ltp, prev = ix.get("ltp"), ix.get("prev_close")
        if not ltp or not prev:
            continue
        on = name in picks["ix"]
        pct = (ltp - prev) / prev * 100
        ticks.append(f'<a class="wh-t{" on" if on else ""}" data-index="{name}" aria-pressed="{"true" if on else "false"}" '
                     f'href="{e(_picks_href(picks["m"], _toggled(picks["ix"], name, list(INDEX_COLOR)), picks.get("x") or []))}" '
                     f'title="{"Take" if on else "Put"} {name} {"off" if on else "on"} the chart"><span class="nm">{_swatch(INDEX_COLOR[name], True)}'
                     f'<b>{name}</b></span><span class="n">{_index_px(ltp)}</span><span class="n {"pos" if pct >= 0 else "neg"}">{_pct(pct)}</span></a>')
    chips = ""
    if can_pick:
        cs = []
        for d in machines:
            k = d["key"]
            fig = f'<span class="n">{money_of(mach_mtm[k], scope["old"].get(k))}</span>' if mach_mtm.get(k) is not None else ""
            if len(series.get(k) or []) > 1:
                on = k in picks["m"]
                cs.append(f'<a class="wh-m{" on" if on else ""}" data-machine="{e(k)}" aria-pressed="{"true" if on else "false"}" '
                          f'href="{e(_picks_href(_toggled(picks["m"], k, order), picks["ix"], picks.get("x") or []))}">{_swatch(color[k])}'
                          f'<b>{e(d["label"])}</b>{fig}</a>')
            else:
                cs.append(f'<span class="wh-m off" data-machine="{e(k)}" aria-disabled="true" title="No line for this machine today yet">'
                          f'{_swatch(color[k])}<b>{e(d["label"])}</b>{fig}</span>')
        chips = '<div class="wh-ms" data-testid="fleet-hero-machines"><span class="wh-add">Add a machine</span>' + "".join(cs) + "</div>"
    # ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) one row (the number, Closed / Open / From high, the tickers), then the
    # chart across the section's whole width, low enough that the table under it is on the first screen; no note line
    wide = hero_chart(lines, ovs, now_min, 900, 170, False, "wide")   # drawn at about its own size on a laptop: words stay readable
    chart = (wide + hero_chart(lines, ovs, now_min, 420, 150, True, "nar")) if wide else \
        '<div class="wh-empty">The day\'s line starts at the first order.</div>'
    return ('<section class="wh" data-testid="fleet-hero">'
            f'<div class="wh-lab"><span class="wh-live">LIVE</span>{label}</div>'
            f'<div class="wh-row"><div class="wh-big" data-testid="fleet-hero-figure">{money_of(mtm, scope["all_old"])}</div>{split}'
            + (f'<div class="wh-ticks">{"".join(ticks)}</div>' if ticks else "")
            + _oldline(scope["includes"])   # ── UI_FLEET_20261225 ──
            + f'</div>{chips}{chart}'
            f'<div class="wh-strip"><div data-testid="fleet-hero-strip">{strip}</div></div></section>')


def _got_it(user: Dict[str, Any], event_id: Any, back: str, note: bool = False) -> str:
    """── UI_FLEET_20261225 ── (TD-358, findings 24 and 26) the one button for an alert, the same words on every page: a form of its
    own with the CSRF token, so it works without the page's script. `back`: the page's own address (the portal sends no referrer,
    so the browser never told where the press came from). `note`: with the optional note (the Alerts page)."""
    return (f'<form class="inline" method="post" action="/alerts/{int(event_id)}/ack"><input type="hidden" name="csrf" value="{e(user["csrf"])}">'
            f'<input type="hidden" name="back" value="{e(back)}">'
            + ('<input name="note" placeholder="note (optional)" maxlength="300">' if note else '<input type="hidden" name="note" value="">')
            + '<button>Got it</button></form>')


def _got_all(user: Dict[str, Any], rows, back: str) -> str:
    """── UI_FLEET_20261225 ── (TD-358, finding 26) "Got it, all": opens a question first. It carries the numbers of the alerts on this
    page, so one that arrives in the meantime is not marked as seen unseen. Nothing for a single alert: its own button is there."""
    ids = [int(r["id"]) for r in rows if not r.get("ack_user") and r["kind"] != "SYSTEM_ALERT"]
    if len(ids) < 2:
        return ""
    return (f'<details class="gotall" data-k="gotall"><summary class="btn">Got it, all</summary><form method="post" action="/alerts/ack-all">'
            f'<input type="hidden" name="csrf" value="{e(user["csrf"])}"><input type="hidden" name="ids" value="{",".join(map(str, ids))}">'
            f'<input type="hidden" name="back" value="{e(back)}"><span>Mark all {len(ids)} alerts below that still wait as seen?</span>'
            f'<button>Yes, all {len(ids)}</button></form></details>')


SHOW = '<noscript><button class="p">Show</button></noscript>'   # ── UI_FLEET_20261225 ── (finding 26) app.js sends a form[data-auto] as soon as a filter changes


def is_error(r: Dict[str, Any]) -> bool:
    """── UI_FLEET_20261225 ── (TD-358, finding 26) something went wrong, by the rule of the alert sounds: a critical alert or a rejected
    order, or a system alert the app marked as an error. A note ("the feed reconnected", the parity report) is not one."""
    return sounds.classify(r.get("kind"), r.get("strategy_id"), r.get("severity"), {}) == "critical"


def _ws(label: str, value: str, sub: str = "", href: str = "") -> str:
    """── FLEET_WEB_HERO_20261218 ── one figure of the strip under the top."""
    tag = "a" if href else "div"
    at = f' href="{href}"' if href else ""
    return (f'<{tag} class="ws"{at}><small>{e(label)}</small>'
            f'<div class="v">{value}</div>' + (f'<div class="s">{sub}</div>' if sub else "") + f"</{tag}>")


# ── FLEET_STRAT_DETAIL_20261221 ── (TD-311) a strategy's box on the Fleet page opens its legs under the machine's row:
# each open leg with entry, live price, P&L, stop, target and where the price stands between them; a strategy that
# exits on its whole MTM gets one bar for the strategy; then today's closed legs with their exit reason. The open
# boxes are in the page address (x = "<machine key>|<strategy id>", repeatable), as the chart's choices are, so the
# live refresh keeps them. strategy_detail() is the one reading of the numbers: the website draws it (_detail_html)
# and the app's Fleet page gets it as data (app_fleet.facts).
_SYM_W = re.compile(r"^([A-Z&]+?)(\d{2})([1-9OND])(\d{2})(\d+(?:\.\d+)?)(CE|PE)$")
_SYM_M = re.compile(r"^([A-Z&]+?)(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(\d+(?:\.\d+)?)(CE|PE)$")
_MON = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
X_MAX = 1   # ── FLEET_STRAT_ONE_20261221 ── (TD-312) one strategy open at a time: the next box closes the one before
PRICES_FROM = "12.0.107"   # the first app version whose report carries live prices, stops and targets
_X_SID = re.compile(r"^[A-Za-z0-9_]{1,24}$")


def leg_name(symbol: Any) -> tuple:
    """("NIFTY 25550 CE", "22 Dec") from NIFTY26D2225550CE (weekly: YY, month 1-9 / O / N / D, DD) or
    ("NIFTY 25550 CE", "Dec") from NIFTY26DEC25550CE (monthly); anything else comes back as it is, with ""."""
    s = str(symbol or "").strip().upper()
    w = _SYM_W.match(s)
    if w:
        mon = _MON["123456789OND".index(w.group(3))]
        return f"{w.group(1)} {w.group(5)} {w.group(6)}", f"{int(w.group(4))} {mon}"
    m = _SYM_M.match(s)
    if m:
        return f"{m.group(1)} {m.group(4)} {m.group(5)}", m.group(3).title()
    return str(symbol or "?"), ""


def contract(symbol: Any, short: Any) -> str:
    """── UI_FLEET_20261225 ── (TD-358, finding 25) a position in words: "Sold 25,450 CE 24 Nov". NIFTY goes without saying, another
    index keeps its name; a text that is no option contract stays as it is."""
    name, exp = leg_name(symbol)
    if exp:
        idx, strike, opt = name.split(" ")
        whole, dot, part = strike.partition(".")
        name = ("" if idx == "NIFTY" else idx + " ") + f"{int(whole):,}{dot}{part} {opt} {exp}"
    return ("Sold " if short else "Bought ") + name


def leg_now(x: Dict[str, Any], marks: Any) -> tuple:
    """── UI_FLEET_20261225 ── (finding 25) (price now, is that price old, P&L) of an open leg, from the machine's own marks {leg id:
    [price, old]}; None where it is not known."""
    mk = marks.get(str(x.get("id") or "")) if isinstance(marks, dict) else None
    ltp, entry = _fnum(mk[0]) if isinstance(mk, (list, tuple)) and mk else None, _fnum(x.get("entry"))
    if ltp is None:
        return None, False, None
    pnl = None if entry is None else round((entry - ltp if x.get("short") else ltp - entry) * (_fnum(x.get("qty")) or 0), 2)
    return ltp, bool(len(mk) > 1 and mk[1]), pnl


def stops_hit(risk: Any) -> str:
    """── UI_FLEET_20261225 ── (finding 25) the app sends what the stops can cost from here as a plus figure (risk_to_stops); it is money you
    would lose, so it is written as a loss."""
    return f"every stop is hit {money(-(_fnum(risk) or 0.0))}"


def _fnum(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def _clamp01(v: float) -> float:
    return round(max(0.0, min(1.0, v)), 4)


def _pts(v: float) -> str:
    return f"{abs(v):,.2f}"


def _leg_bar(entry: Optional[float], ltp: Optional[float], sl: Optional[float], tp: Optional[float],
             short: bool = False) -> Optional[Dict[str, Any]]:
    """Where the live price stands: 0 = the left end, 1 = the stop (or, with no stop, the entry). The left end is the
    target when the leg has one, else the entry. None when there is no live price or neither level."""
    if ltp is None or (sl is None and tp is None):
        return None
    if sl is not None and tp is not None:
        span = sl - tp
        if not span:
            return None
        pos = (ltp - tp) / span
        text = ("at or past the stop" if pos >= 1 else "at or past the target" if pos <= 0
                else f"{_pts(ltp - tp)} pts to target · {_pts(sl - ltp)} pts to stop")
        return {"pos": _clamp01(pos), "mark": _clamp01((entry - tp) / span) if entry is not None else None,
                "left": "target", "right": "stop", "text": text}
    if entry is None:
        return None
    if sl is not None:
        span = sl - entry
        if not span:   # ── UI_CHECK_20261228 ── a sold leg whose stop moved to its entry price: from 0 to the stop
            return {"pos": _clamp01(ltp / sl), "mark": None, "left": "zero", "right": "stop",
                    "text": "at or past the stop" if ltp >= sl else f"{_pts(sl - ltp)} pts to stop"} if short and sl > 0 else None
        pos = (ltp - entry) / span
        return {"pos": _clamp01(pos), "mark": None, "left": "entry", "right": "stop",
                "text": "at or past the stop" if pos >= 1 else f"{_pts(sl - ltp)} pts to stop"}
    span = entry - tp
    if not span:
        return None
    pos = (ltp - tp) / span
    return {"pos": _clamp01(pos), "mark": None, "left": "target", "right": "entry",
            "text": "at or past the target" if pos <= 0 else f"{_pts(ltp - tp)} pts to target"}


def _trail(tr: Any, entry: Optional[float], ltp: Optional[float], sl: Optional[float]) -> Optional[Dict[str, Any]]:
    """── IC_TRAIL_VIEW_20261222 ── (TD-319) a bought leg's trailing SL as its machine sent it (snapshot.py `trails`), and its
    bar. Not started: from the level where it starts (left) to the stop (right), the entry marked. Started: from the
    high (left) to the trailing SL (right). None when the report has none for this leg (another leg, an older app)."""
    if not isinstance(tr, dict):
        return None
    high, at, tsl = _fnum(tr.get("high")), _fnum(tr.get("arm_at")), _fnum(tr.get("sl"))
    armed = bool(tr.get("armed")) and tsl is not None
    if high is None or at is None:
        return None
    out: Dict[str, Any] = {"armed": armed, "high": high, "arm_at": at, "sl": tsl if armed else None,
                           "arm_pct": _fnum(tr.get("arm_pct")), "give_pct": _fnum(tr.get("give_pct")), "bar": None}
    left, right = (high, tsl) if armed else (at, sl if sl is not None else entry)
    if ltp is None or right is None or left <= right:
        return out
    pos = (left - ltp) / (left - right)
    if armed:
        text = "at or past the trailing SL" if pos >= 1 else f"{_pts(ltp - tsl)} pts to trailing SL"
    else:
        text = ("at or past the stop" if pos >= 1 and sl is not None else
                "starts if this minute closes here" if pos <= 0 else f"{_pts(at - ltp)} pts to trailing start")
        if sl is not None and pos < 1:
            text += f" · {_pts(ltp - sl)} pts to stop"
    out["bar"] = {"pos": _clamp01(pos), "mark": _clamp01((left - entry) / (left - right)) if entry is not None and not armed else None,
                  "left": "high" if armed else "trail", "right": "stop", "text": text}
    return out


def _trail_note(t: Dict[str, Any]) -> str:
    """── IC_TRAIL_VIEW_20261222 ── the line under the bar: the high and the SL it gives, or where the trailing starts."""
    if t["armed"]:
        return f'Trailing SL <b>{_px(t["sl"])}</b> · high <b>{_px(t["high"])}</b>'
    pct = f' (+{t["arm_pct"]:g}%)' if t["arm_pct"] is not None else ""
    return f'Trailing SL starts at <b>{_px(t["arm_at"])}</b>{pct} · high <b>{_px(t["high"])}</b>'


def _whole_bar(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A strategy that exits on its whole MTM: where today's MTM stands between the level it books at (left) and its
    stop (right). The app sends `stop` (₹, negative) and, from the FLEET_STRAT_DETAIL release on, `target` {"kind", "at"}."""
    stop = _fnum(row.get("stop"))
    tgt = row.get("target") if isinstance(row.get("target"), dict) else None
    at = _fnum(tgt.get("at")) if tgt else None
    if stop is None and at is None:
        return None
    mtm = float(_fnum(row.get("gross")) or 0)
    kind = "bank" if tgt and tgt.get("kind") == "bank" else "target"
    if stop is not None and at is not None and at > stop:
        span = at - stop
        pos = (at - mtm) / span
        text = (f"at or past the {kind}" if pos <= 0 else "at or past the stop" if pos >= 1
                else f"{inr(at - mtm, sign=False)} to the {kind} · {inr(mtm - stop, sign=False)} above the stop")
        return {"stop": stop, "target": at, "kind": kind, "pos": _clamp01(pos), "mark": _clamp01(at / span), "text": text}
    if stop is not None and stop < 0:
        pos = mtm / stop
        return {"stop": stop, "target": None, "kind": kind, "pos": _clamp01(pos), "mark": None,
                "text": "at or past the stop" if pos >= 1 else f"{inr(mtm - stop, sign=False)} above the stop"}
    if at is not None and at > 0:
        pos = (at - mtm) / at
        return {"stop": None, "target": at, "kind": kind, "pos": _clamp01(pos), "mark": None,
                "text": f"at or past the {kind}" if pos <= 0 else f"{inr(at - mtm, sign=False)} to the {kind}"}
    return None


def _entry_day(ts: Any, day: Any) -> str:
    """── FLEET_STRAT_ONE_20261221 ── (DEF-231) "18 Dec" for a leg entered on a day other than `day` (carried overnight), else ""."""
    try:
        d = datetime.fromtimestamp(float(ts), IST)
    except Exception:
        return ""
    return "" if d.strftime("%Y-%m-%d") == str(day) else f"{d.day} {d:%b}"


def _no_prices_note(app_version: Any) -> str:
    """── FLEET_STRAT_ONE_20261221 ── (DEF-230) why a machine's legs have no price: its app is older than PRICES_FROM. Said with the
    version it runs, at the top of the panel, so "—" does not read as a price feed that stopped."""
    v = str(app_version or "").strip()
    return ((f"This machine runs v{v}, which does not send live prices, stops and targets yet. " if v
             else "This machine's app does not send live prices, stops and targets yet. ")
            + f"Update its app to v{PRICES_FROM} or later to see them.")


def strategy_detail(key: str, snap: Optional[Dict[str, Any]], row: Dict[str, Any], legs: Iterable[Dict[str, Any]],
                    app_version: Any = None) -> Dict[str, Any]:
    """One strategy on one machine, today: its open legs (with the machine's latest marks), today's closed legs and the
    whole-strategy bar. `legs` = the machine's legs of today (store.fleet_legs); `row` = the strategy's row in the
    machine's snapshot. Every figure is a number or None; the two drawers format them."""
    data = (snap or {}).get("data") or {}
    marks = data.get("marks") if isinstance(data.get("marks"), dict) else None
    trails = data.get("trails") if isinstance(data.get("trails"), dict) else {}   # ── IC_TRAIL_VIEW_20261222 ──
    sid = str(row.get("id") or "")
    day = str((snap or {}).get("day") or data.get("day") or now_ist_day(time.time()))   # ── FLEET_STRAT_ONE_20261221 ── a leg from an earlier day shows its date
    opn, closed = [], []
    for lg in legs or []:
        if not isinstance(lg, dict) or str(lg.get("strategy_id") or "") != sid:
            continue
        short = bool(lg.get("short"))
        qty = int(_fnum(lg.get("qty")) or 0)
        name, exp = leg_name(lg.get("symbol"))
        entry = _fnum(lg.get("entry"))
        v: Dict[str, Any] = {"id": str(lg.get("id") or ""), "side": "SELL" if short else "BUY", "name": name, "expiry": exp,
                             "qty": qty, "entry": entry, "entry_ts": lg.get("entry_ts"), "entry_day": _entry_day(lg.get("entry_ts"), day)}
        if lg.get("open"):
            mk = (marks or {}).get(v["id"])
            ltp = _fnum(mk[0]) if isinstance(mk, (list, tuple)) and mk else None
            sl, tp = _fnum(lg.get("sl")), _fnum(lg.get("tp"))
            t = _trail(trails.get(v["id"]), entry, ltp, sl)   # ── IC_TRAIL_VIEW_20261222 ── its bar stands in for the plain one
            tbar = t.pop("bar") if t else None
            v.update(ltp=ltp, stale=bool(ltp is not None and len(mk) > 1 and mk[1]), sl=sl, tp=tp,
                     pnl=round(((entry - ltp) if short else (ltp - entry)) * qty, 2) if ltp is not None and entry is not None else None,
                     bar=tbar or _leg_bar(entry, ltp, sl, tp, short), trail=t)
            opn.append(v)
        else:
            v.update(exit=_fnum(lg.get("exit")), exit_ts=lg.get("exit_ts"), reason=str(lg.get("reason") or ""),
                     pnl=_fnum(lg.get("gross")))
            closed.append(v)
    opn.sort(key=lambda v: (int(v["entry_ts"] or 0), v["side"] != "SELL", v["name"]))
    closed.sort(key=lambda v: (int(v["exit_ts"] or 0), v["side"] != "SELL", v["name"]))
    return {"key": key, "id": sid, "name": str(row.get("codename") or sid or "?"),
            "mtm": _fnum(row.get("gross")), "realised": _fnum(row.get("realised")), "unrealised": _fnum(row.get("unrealised")),
            "open": opn, "closed": closed, "whole": _whole_bar(row) if opn else None,
            "prices": marks is not None, "asof": (snap or {}).get("ts"),
            "note": "" if marks is not None or not opn else _no_prices_note(app_version)}   # ── FLEET_STRAT_ONE_20261221 ──


def x_picks(values: Optional[Iterable[str]], devs) -> List[str]:
    """The open strategy boxes from the page address: "<machine key>|<strategy id>", a machine in the fleet only."""
    keys = {d["key"] for d in devs}
    out: List[str] = []
    for v in values or []:
        k, sep, sid = str(v).rpartition("|")
        if sep and k in keys and _X_SID.match(sid) and v not in out:
            out.append(str(v))
    return out[-X_MAX:]   # ── FLEET_STRAT_ONE_20261221 ── the last one asked for


def _x_toggled(xs: List[str], item: str) -> List[str]:
    return [] if item in xs else [item]   # ── FLEET_STRAT_ONE_20261221 ── opening a box closes the one that was open


def _bar_svg(pos: float, mark: Optional[float] = None) -> str:
    """The distance bar (no inline style: the CSP allows none): green end = left, red end = right, a thick tick for
    the live figure and a thin one for the entry (or ₹0)."""
    tick = f'<rect class="xb-e" x="{mark * 200 - 0.5:.1f}" y="2" width="1" height="10"/>' if mark is not None else ""
    return ('<svg class="xb" viewBox="0 0 200 14" preserveAspectRatio="none" aria-hidden="true">'
            '<rect class="xb-g" x="0" y="4" width="70" height="6"/><rect class="xb-m" x="70" y="4" width="60" height="6"/>'
            f'<rect class="xb-r" x="130" y="4" width="70" height="6"/>{tick}'
            f'<rect class="xb-p" x="{max(0.0, min(197.0, pos * 200 - 1.5)):.1f}" y="0" width="3" height="14"/></svg>')


def _px(v: Optional[float]) -> str:
    return f"{v:,.2f}" if v is not None else "—"


def _quiet_note(old: Any) -> str:   # ── UI_FLEET_20261225 ── (TD-358, finding 11)
    return f"Not reporting since {hm(old)}. These are its last figures."


def _entered(v: Dict[str, Any]) -> str:
    """── FLEET_STRAT_ONE_20261221 ── (DEF-231) when a leg was entered: the time, with the date before it for an earlier day."""
    if not v.get("entry_ts"):
        return "—"
    return (f'{e(v["entry_day"])} ' if v.get("entry_day") else "") + hm(v["entry_ts"])


def _detail_html(d: Dict[str, Any], close_href: str, old: Optional[float] = None) -> str:   # ── UI_FLEET_20261225 ── old = old_since()
    n_open, n_closed = len(d["open"]), len(d["closed"])
    counts = " · ".join(x for x in (f'{n_open} leg{"" if n_open == 1 else "s"} open' if n_open else "",
                                    f"{n_closed} closed today" if n_closed else "") if x) or "no legs today"
    head = (f'<div class="xh"><b class="n">{e(d["name"])}</b><span class="f">MTM <b>{money(d["mtm"])}</b></span>'
            f'<span class="f">closed <b>{money(d["realised"])}</b></span>'
            + (f'<span class="f">open <b>{money(d["unrealised"])}</b></span>' if n_open else "")
            + f'<span class="f">{counts}</span><span class="r">'
            f'<a href="/trades?{urlencode({"device": d["key"], "strategy": d["id"]})}">Trades →</a>'
            f'<a class="xc-x" data-live-nav href="{e(close_href)}">Close ✕</a></span></div>')
    whole = ""
    w = d["whole"]
    if w:
        whole = ('<div class="xs"><span>Whole strategy'
                 + (f': {e(w["kind"])} at <b class="pos">{inr(w["target"])}</b>' if w["target"] is not None else "") + '</span>'
                 + _bar_svg(w["pos"], w["mark"])
                 + (f'<span>stop at <b class="neg">{inr(w["stop"])}</b></span>' if w["stop"] is not None else "")
                 + f'<span>{e(w["text"])}</span></div>')
    body = ""
    if n_open:
        bars = any(v["bar"] or v["trail"] for v in d["open"])   # ── IC_TRAIL_VIEW_20261222 ── or a trailing SL to name
        ends = "TARGET ← PRICE → STOP" if any(v["bar"] and v["bar"]["left"] == "target" and v["bar"]["right"] == "stop" for v in d["open"]) \
            else "PRICE → STOP" if any(v["bar"] and v["bar"]["right"] == "stop" for v in d["open"]) else "TARGET ← PRICE"
        trs = []
        for v in d["open"]:
            sub = " · ".join(x for x in (v["expiry"], f'{v["qty"]} qty') if x)
            pnl = v["pnl"]
            bar = ""
            if bars:
                b = v["bar"]
                bar = (f'{_bar_svg(b["pos"], b["mark"])}<small>'
                       f'{"from entry · " if b["left"] == "entry" else ""}{e(b["text"])}</small>' if b else "")
                if v["trail"]:   # ── IC_TRAIL_VIEW_20261222 ──
                    bar += f'<small class="tr{" on" if v["trail"]["armed"] else ""}">{_trail_note(v["trail"])}</small>'
                bar = f'<td class="w">{bar}</td>'
            trs.append(
                f'<tr><td><span class="sd {"s" if v["side"] == "SELL" else "b"}">{v["side"]}</span><b>{e(v["name"])}</b><small>{e(sub)}</small></td>'
                f'<td data-l="Entered">{_entered(v)}</td><td data-l="Entry">{_px(v["entry"])}</td>'
                f'<td data-l="LTP"><b>{_px(v["ltp"])}</b>{"<small>old</small>" if v["stale"] else ""}</td>'
                f'<td data-l="P&amp;L" class="{"pos" if (pnl or 0) > 0 else "neg" if (pnl or 0) < 0 else ""}"><b>{inr(pnl) if pnl is not None else "—"}</b></td>'
                f'<td data-l="Target"{"" if v["tp"] is not None else " class=na"}>{_px(v["tp"])}</td>'
                f'<td data-l="Stop"{"" if v["sl"] is not None else " class=na"}>{_px(v["sl"])}</td>{bar}</tr>')
        body += ('<table class="xt"><tr><th>OPEN LEGS</th><th>ENTERED</th><th>ENTRY</th><th>LTP</th><th>P&amp;L</th><th>TARGET</th><th>STOP</th>'
                 + (f'<th class="w">{ends}</th>' if bars else "") + f'</tr>{"".join(trs)}</table>')
    if n_closed:
        trs = []
        for v in d["closed"]:
            pnl = v["pnl"]
            trs.append(
                f'<tr><td><span class="sd {"s" if v["side"] == "SELL" else "b"}">{v["side"]}</span>{e(v["name"])}<small>{v["qty"]} qty</small></td>'
                f'<td data-l="In → out">{_entered(v)} → {hm(v["exit_ts"]) if v["exit_ts"] else "—"}</td>'
                f'<td data-l="Price">{_px(v["entry"])} → {_px(v["exit"])}</td><td data-l="Exit">{e(v["reason"] or "—")}</td>'
                f'<td data-l="P&amp;L" class="{"pos" if (pnl or 0) > 0 else "neg" if (pnl or 0) < 0 else ""}">{inr(pnl) if pnl is not None else "—"}</td></tr>')
        body += f'<div class="xc"><h5>CLOSED TODAY</h5><table class="xt">{"".join(trs)}</table></div>'
    if not n_open and not n_closed:
        body = '<p class="xf">No legs of today reported for this strategy yet.</p>'
    foot = ""
    if n_open and d["prices"]:
        foot = f'<div class="xf">Prices as this machine reported them at {hms(d["asof"])} · sent every 5 s in market hours</div>'
    note = f'<div class="xw">{e(d["note"])}</div>' if d.get("note") else ""   # ── FLEET_STRAT_ONE_20261221 ── (DEF-230) above the legs, not under them
    if old:   # ── UI_FLEET_20261225 ── (TD-358, finding 11)
        note = f'<div class="xw">{_quiet_note(old)}</div>' + note
    return f'<div class="xd{" old" if old else ""}" data-x="{e(d["key"])}|{e(d["id"])}">{head}{note}{whole}{body}{foot}</div>'


def fleet_page(user, devs, snaps, unacked, now, today, channel: str = "Telegram",   # ── FLEET_SWITCH_LABEL_20261127 ── channel
               attention=(), series=None, feed=(), partial: bool = False,
               min_version: Optional[str] = None,   # ── FLEET_OUTDATED_WIDE_20261130 ──
               indices=None, picks=None,            # ── FLEET_WEB_HERO_20261218 ── index lines; the chart's choices
               legs=None) -> str:                   # ── FLEET_STRAT_DETAIL_20261221 ── today's legs by machine (store.fleet_legs), for the open boxes
    """── FLEET_PORTAL_REDESIGN_20261127 ── fleet boxes, Needs attention, machines × strategies, live feed."""
    series = series or {}
    pk = picks or {"m": [], "ix": ["NIFTY"]}
    xs = list(pk.get("x") or [])
    labels = {d["key"]: d["label"] for d in devs}
    total_mtm = total_booked = total_risk = 0.0
    total_real = total_unreal = 0.0   # ── FLEET_WEB_HERO_20261218 ── Closed / Open
    total_open = online = 0
    risk_known = False
    offline_names, items, mach = [], [], []
    n_old = 0   # ── FLEET_OUTDATED_WIDE_20261130 ── machines on an old version
    strat_machines: Dict[str, int] = {}
    strat_tot: Dict[str, float] = {}
    strat_live = set()   # ── UI_FLEET_20261225 ── the strategies with a figure of a machine that reports; the other sums are old
    scope = fleet_scope(devs, snaps, now)   # ── UI_FLEET_20261225 ── (TD-358, finding 11) who reports, whose figures are old
    for d in devs:
        s = snaps.get(d["key"]) or {}
        data, is_today, tot, rows, broker = _machine_facts(d, s, today, now)
        st_cls, st_txt = status(d, s, now)
        online += st_cls == "ok"
        n_old += out_of_date(d.get("app_version"), min_version)
        if st_cls in ("bad", "warn", "idle"):
            offline_names.append(d["label"])
        total_mtm += float(tot.get("gross") or 0)   # ── FLEET_MTM_AND_SUMMARY_20261127 ── MTM, as the app's headline
        total_real += float(tot.get("realised") or 0)     # ── FLEET_WEB_HERO_20261218 ──
        total_unreal += float(tot.get("unrealised") or 0)
        total_booked += booked_net(tot) or 0.0 if tot else 0.0
        total_open += int(tot.get("open_legs") or 0)
        if tot.get("stops_known"):
            risk_known = True
            total_risk += float(tot.get("risk_to_stops") or 0)
        cells = {}
        for r in rows:
            name = str(r.get("codename") or r.get("id") or "?")
            cells[name] = r
            strat_machines[name] = strat_machines.get(name, 0) + 1
            strat_tot[name] = strat_tot.get(name, 0.0) + float(r.get("gross") or 0)
            if not old_since(d, s, now):
                strat_live.add(name)
        n_un = int(unacked.get(d["key"], 0))
        kite_bad = isinstance(broker, dict) and not broker.get("trade_ready")
        problem = st_cls in ("bad", "warn", "paused") or n_un > 0 or kite_bad or bool(data.get("error"))
        mach.append(dict(d=d, s=s, tot=tot, cells=cells, st=(st_cls, st_txt), n_un=n_un, broker=broker, problem=problem,
                         data=data, is_today=is_today, old=scope["old"].get(d["key"])))   # ── UI_FLEET_20261225 ──
        # Needs attention: machines
        if st_cls in ("bad", "warn"):
            legs_txt = f' · {int(tot.get("open_legs") or 0)} open legs not being reported' if tot.get("open_legs") else ""
            items.append(("🔴", f'<b>{e(d["label"])}</b> — {"offline" if st_cls == "bad" else "late"}: no check-in for '
                                f'{ago(d.get("last_seen"), now).replace(" ago", "")}{legs_txt}', d.get("last_seen"), d["key"], None))
        if kite_bad and kite_attention_due(data, now):   # ── KITE_ATTN_HOURS_20261218 ──
            what = "Kite trading is off" if broker.get("logged_in") else "Kite not logged in; it cannot take trades"
            items.append(("🔑", f'<b>{e(d["label"])}</b> — {what}', broker.get("checked_at"), d["key"], None))
        if data.get("error") and is_today:
            items.append(("⚠️", f'<b>{e(d["label"])}</b> — the app could not build its numbers', s.get("ts"), d["key"], None))
    mach.sort(key=lambda m: (not m["problem"], -float(m["tot"].get("gross") or 0), str(m["d"]["label"]).lower()))
    cols = sorted(strat_machines, key=lambda k: (-strat_machines[k], k.lower()))

    # ── the top: the app's hero for the fleet (── FLEET_WEB_HERO_20261218 ──, TD-296; was five boxes)
    un_total = sum(unacked.values())
    oldest = min((a["ts"] for a in attention), default=None)
    strip = (_ws("Booked after charges", money(total_booked), "closed trades")
             + _ws("Open legs", str(total_open), "If " + stops_hit(total_risk) if risk_known and total_open else "across the fleet")   # ── UI_FLEET_20261225 ── was "risk to stops +₹…"
             + _ws("Machines online", f'{online} <span class="muted">/ {len(devs)}</span>',
                   " · ".join(x for x in (e(", ".join(offline_names[:3]) + (" not reporting" if offline_names else "")) or "all reporting",
                                          f"{n_old} out of date" if n_old else "") if x))   # ── FLEET_OUTDATED_WIDE_20261130 ──
             + _ws("Alerts waiting", f'<span class="{"neg" if un_total else ""}">{un_total}</span>',
                   f"oldest {hm(oldest)}" if oldest else "none", "/alerts?unacked=1&amp;days=7"))
    split_ok = abs(total_real + total_unreal - total_mtm) < 0.01   # the parts make the whole, or they are left out
    hero = hero_html(devs, series, indices, picks, now, total_mtm, total_real if split_ok else None,
                     total_unreal if split_ok else None,
                     {m["d"]["key"]: (m["tot"].get("gross") if m["tot"] else None) for m in mach}, strip, scope)

    # ── needs attention
    rows_att = []
    here = _picks_href(pk["m"], pk["ix"], xs)   # ── UI_FLEET_20261225 ── this page with its choices: "Got it" comes back to it
    for a in list(attention)[:5]:
        rows_att.append(
            f'<div class="row"><span class="ic">{KIND_ICON.get(a["kind"], "🚨")}</span><span class="t"><b>{e(labels.get(a["device_key"], "?"))}'
            f'{(" · " + e(a["codename"])) if a.get("codename") else ""}</b> — {e(strategies.say(a.get("summary")))}</span><time>{hm(a["ts"])}</time>'
            f'{_got_it(user, a["id"], here)}</div>')   # ── UI_FLEET_20261225 ── was "Acknowledge"
    for icon, text, ts, key, _ in items:
        rows_att.append(f'<div class="row"><span class="ic">{icon}</span><span class="t">{text}</span><time>{hm(ts) if ts else ""}</time>'
                        f'<a class="btn" href="/machine/{e(key)}">Open</a></div>')
    more = un_total - min(len(attention), 5)
    att = '<p class="att-ok">Nothing needs you</p>' if devs else ""   # ── UI_FLEET_20261225 ── (finding 24)
    if rows_att:
        att = (f'<div class="att"><h4>NEEDS ATTENTION <span>{min(len(attention), 5) + len(items) + max(more, 0)}</span></h4>{"".join(rows_att)}'
               + (f'<div class="more"><a href="/alerts?unacked=1&amp;days=7">+{more} more waiting → Alerts</a></div>' if more > 0 else "")
               + '</div>')

    # ── machines × strategies (desktop) and machine rows (phone)
    trs, mrows = [], []
    for m in mach:
        d, tot, (st_cls, st_txt) = m["d"], m["tot"], m["st"]
        key = d["key"]
        tags = ""
        if st_cls != "ok":
            tags += f'<span class="tag {"t-bad" if st_cls == "bad" else "t-warn"}">{st_txt}</span>'
        tags += update_tag(d.get("app_version"), min_version, key)   # ── FLEET_OUTDATED_WIDE_20261130 / REMOTE_UPDATE_20261216 ──
        kite = kite_chip(m["broker"], now) if (isinstance(m["broker"], dict) and not m["broker"].get("trade_ready")) else ""
        if m["n_un"]:
            tags += (f'<a href="/alerts?{urlencode({"device": key, "unacked": "1", "days": "7"})}">'
                     f'<span class="tag t-bad">{m["n_un"]} alert{"" if m["n_un"] == 1 else "s"}</span></a>')
        k_ok = isinstance(m["broker"], dict) and m["broker"].get("trade_ready")
        sub = (f'v{e(d.get("app_version") or "?")} · '   # ── REMOTE_UPDATE_20261216 ── each machine's version
               + f'{"updated " + ago(m["s"].get("ts"), now) if m["s"] else "no report yet"}'
               + (" · Kite ✓" if k_ok else "")
               + ("" if d.get("relay", 1) else f" · not sent to {e(channel)}"))   # ── FLEET_SWITCH_LABEL_20261127 ──
        mtm = tot.get("gross")
        old = m["old"]   # ── UI_FLEET_20261225 ── the time its figures are from, when they are old: grey, and no "in a trade now"
        line = _series(series.get(key, []))
        tds = []
        panels = []   # ── FLEET_STRAT_DETAIL_20261221 ── the opened boxes of this machine, in column order
        xhref, xopen = {}, set()
        for c in cols:
            r = m["cells"].get(c)
            if not r:
                tds.append('<td class="dash">·</td>')
                continue
            v = float(r.get("gross") or 0)
            ol = int(r.get("open_legs") or 0)
            live = ' <span class="live-dot">●</span>' if (ol or r.get("state") == "OPEN") and not old else ""
            xk = f'{key}|{r.get("id")}'
            is_open = xk in xs
            xhref[c] = _picks_href(pk["m"], pk["ix"], _x_toggled(xs, xk)) if _X_SID.match(str(r.get("id") or "")) else None
            if is_open:
                xopen.add(c)
                panels.append(_detail_html(strategy_detail(key, m["s"], r, (legs or {}).get(key) or [], d.get("app_version")), xhref[c], old))
            inner = (f'{inr(v)}{live}<small>{e(r.get("closed_trades") or 0)} tr'
                     f'{f" · {ol} legs open" if ol else ""}</small>')
            tds.append(f'<td class="{"h-old" if old else _heat(v)}{" sel" if is_open else ""}">'
                       + (f'<a class="cx" data-live-nav href="{e(xhref[c])}" title="{"Close" if is_open else "Show"} {e(c)}&#39;s legs">{inner}</a>'
                          if xhref[c] else inner) + '</td>')
        trs.append(f'<tr><td class="nm"><span class="dot d-{st_cls}"></span><a href="/machine/{e(key)}">{e(d["label"])}</a>{tags}{kite}'
                   f'<small>{sub}</small></td>{"".join(tds)}'
                   f'<td class="tot">{money_of(mtm, old) if m["tot"] else "—"}</td>'
                   f'<td class="tot" data-col="booked">{money_of(booked_net(tot), old) if tot else "—"}</td></tr>')   # ── FLEET_DASH_LAYOUT_20261218 ── its own column; ── FLEET_FEED_SCROLL_20261218 ── no Today column
        if panels:
            trs.append(f'<tr class="xp"><td colspan="{len(cols) + 3}">{"".join(panels)}</td></tr>')
        chips = "".join(
            (f'<a class="cx {"h-old" if old else _heat(float(r.get("gross") or 0))}{" sel" if c in xopen else ""}" data-live-nav href="{e(xhref[c])}">'
             if xhref.get(c) else f'<span class="{"h-old" if old else _heat(float(r.get("gross") or 0))}">')
            + f'{e(c)} <b>{inr(r.get("gross") or 0)}</b>'
            f'{" <span class=live-dot>●</span>" if (int(r.get("open_legs") or 0) or r.get("state") == "OPEN") and not old else ""}'
            f'<small>{e(r.get("closed_trades") or 0)} tr</small>' + ("</a>" if xhref.get(c) else "</span>")
            for c, r in m["cells"].items()) or '<span class="none">No live trades today</span>'
        mrows.append(f'<div class="mrow"><div class="h"><span class="dot d-{st_cls}"></span><a href="/machine/{e(key)}">{e(d["label"])}</a>'
                     f'{tags}{kite}<span class="mt">{money_of(mtm, old) if m["tot"] else "—"}</span></div>'
                     f'<div class="sub"><span>{sub} · booked <span class="nw">{inr(booked_net(tot)) if tot else "—"}</span></span>'
                     f'{spark(line, 70, 18, "old" if old else "neg" if (mtm or 0) < 0 else "pos", fill=False) if len(line) > 1 else ""}</div>'
                     f'<div class="cells">{chips}</div>{"".join(panels)}</div>')
    if devs:
        fleet_tds = "".join(f'<td class="{"muted" if c not in strat_live else "pos" if strat_tot[c] > 0 else "neg" if strat_tot[c] < 0 else ""}"><b>{inr(strat_tot[c])}</b>'
                            f'<small>{strat_machines[c]} mach.</small></td>' for c in cols)
        trs.append(f'<tr class="fleet"><td class="nm">Fleet</td>{fleet_tds}<td class="tot">{money(total_mtm)}</td>'
                   f'<td class="tot" data-col="booked">{money(total_booked)}</td></tr>')
        head = "".join(f"<th>{e(c)}</th>" for c in cols)
        grid = (f'<div class="box"><h4>MACHINES × STRATEGIES · MTM TODAY <a href="/day">Day summary →</a></h4>'
                f'<div class="mx"><table><tr><th>Machine</th>{head}<th>MTM today</th><th class="bk" title="Closed trades after charges: the actual P&amp;L of the day so far">Booked after charges</th></tr>{"".join(trs)}</table></div>'
                '<div class="legend"><span><i class="sw h-p3"></i>profit</span><span><i class="sw h-n3"></i>loss</span>'
                '<span><b class="live-dot">●</b> in a trade now</span><span>· = not traded today</span>'
                + ('<span><i class="sw h-old"></i>as it was when the machine stopped reporting</span>' if scope["old"] else "") +   # ── UI_FLEET_20261225 ──
                '<span>Click a strategy box for its legs · a machine for its page</span></div>'
                f'<div class="mlist">{"".join(mrows)}'
                + (f'<div class="fleetrow">Fleet by strategy: ' + " · ".join(f'{e(c)} {money_of(strat_tot[c], c not in strat_live)}' for c in cols) + '</div>' if cols else "")
                + '</div></div>')
    else:
        grid = '<div class="box"><p class="empty">No machine is in the fleet yet.</p></div>'
    # ── FLEET_DASH_LAYOUT_20261218 ── the top is as wide as the table; the live feed is back at the upper right
    body = f'<div class="side fl"><div class="side-l">{hero}{att}{grid}</div>{_feed(feed, labels)}</div>'   # ── FLEET_ADMIN_IN_LICENSE_20261130 ── no approval lists here
    return layout("Fleet", body, user, "/", live=True, badge=un_total, partial=partial)


def machine_page(user, d, s, now, today, channel, alerts, open_legs, events, series, badge: int = 0,
                 partial: bool = False, min_version: Optional[str] = None) -> str:   # ── FLEET_OUTDATED_WIDE_20261130 ──
    """── FLEET_PORTAL_REDESIGN_20261127 ── one machine: its numbers, strategies, open positions, today's events,
    and (admins) its switches."""
    data, is_today, tot, rows, broker = _machine_facts(d, s, today, now)
    st_cls, st_txt = status(d, s, now)
    key = d["key"]
    old = old_since(d, s, now)   # ── UI_FLEET_20261225 ── (TD-358, finding 11) its figures are from then: said, and drawn grey
    n_un = sum(1 for a in alerts if not a.get("ack_user") and a["kind"] in ("CRITICAL", "ORDER_REJECTED"))
    mtm = tot.get("gross")
    line = _series(series)
    head = (f'<div class="mhead"><div><a class="back" href="/">← Fleet</a><h1><span class="dot d-{st_cls}"></span>{e(d["label"])}'
            f'<span class="badge b-{st_cls}">{st_txt}</span>{kite_chip(broker, now)}{update_tag(d.get("app_version"), min_version, d["key"])}'
            + (f'<a href="/alerts?{urlencode({"device": key, "unacked": "1", "days": "7"})}"><span class="tag t-bad">{n_un} alert{"" if n_un == 1 else "s"} waiting</span></a>' if n_un else "")
            + f'</h1><div class="meta">seen {ago(d.get("last_seen"), now)} · v{e(d.get("app_version") or "?")} · {e(d.get("tier") or "")}'
            f' · {("sent to " if d.get("relay", 1) else "not sent to ") + e(channel)}'   # ── FLEET_SWITCH_LABEL_20261127 ──
            + (f' · numbers from {hms(s.get("ts"))} IST' if s else "")
            + f' · <a href="/machine/{e(key)}/support">Support →</a>' + '</div></div></div>')   # ── SUPPORT_DOOR_20261214 ──
    kp = ('<div class="hero">'
          f'<div class="k big"><div><small>MTM today</small><div class="v">{money_of(mtm, old) if tot else "—"}</div>'
          f'<div class="s">realised + open, before charges</div></div>{spark(line, 200, 50, "old" if old else "neg" if (mtm or 0) < 0 else "pos")}</div>'
          + _kpi("Booked after charges", money_of(booked_net(tot), old) if tot else "—", "realised − charges")   # ── FLEET_MTM_AND_SUMMARY_20261127 ──
          + _kpi("Realised", money_of(tot.get("realised"), old) if tot else "—", "closed today")
          + _kpi("Open P&L", money_of(tot.get("unrealised"), old) if tot else "—", f'{e(tot.get("open_legs", 0))} open legs')
          + _kpi("Charges", money_of(-float(tot["charges"]), old) if tot.get("charges") else "—",
                 f'{e(tot.get("closed_trades", 0))} closed trades' + (" · if " + stops_hit(tot.get("risk_to_stops")) if tot.get("stops_known") else ""))   # ── UI_FLEET_20261225 ──
          + '</div>')
    notes = []
    if old:   # ── UI_FLEET_20261225 ──
        notes.append(_quiet_note(old))
    if data.get("error"):
        notes.append(f"The app could not build its numbers: {e(data['error'])}")
    if tot.get("approx") or tot.get("marks_stale"):
        notes.append("Some marks are approximate or stale.")
    if d.get("dropped"):
        notes.append(f"{e(d['dropped'])} events were dropped on the machine (outbox full).")
    note_html = "".join(f'<div class="warnbox">{n}</div>' for n in notes)
    srows = "".join(
        f'<tr><td><b>{e(r.get("codename") or r.get("id"))}</b></td><td><span class="chip {"k-TRADE_ENTRY" if r.get("state") == "OPEN" and not old else ""}">{e(r.get("state"))}</span></td>'
        f'<td class="r">{e(r.get("open_legs") or 0)}</td><td class="r">{e(r.get("closed_trades") or 0)}</td>'
        f'<td class="r">{money_of(r.get("realised"), old)}</td><td class="r">{money_of(r.get("unrealised"), old) if r.get("open_legs") else "—"}</td>'
        f'<td class="r">{money_of(r.get("gross"), old)}</td></tr>' for r in rows)
    strat = ('<div class="box"><h4>STRATEGIES TODAY</h4><div class="tbl"><table><tr><th>Strategy</th><th>State</th><th class="r">Open legs</th>'
             f'<th class="r">Closed</th><th class="r">Realised</th><th class="r">Open P&amp;L</th><th class="r">MTM</th></tr>{srows}</table></div></div>'
             if srows else '<div class="box"><h4>STRATEGIES TODAY</h4><p class="empty">No live trades today.</p></div>')
    # ── UI_FLEET_20261225 ── (TD-358, finding 25) contracts in words, code names, and the price now and the P&L of each leg when this
    # machine's app sends its prices (leg_now); else those two columns are left out and one line says why
    marks = data.get("marks") if is_today and isinstance(data.get("marks"), dict) else None
    lrows = ""
    for lg in open_legs:
        x = lg["data"]
        ltp, stale, pnl = leg_now(x, marks)
        now_td = (f'<td class="r" data-l="Now">{_px(ltp)}{" <small>old</small>" if stale else ""}</td>'
                  f'<td class="r pl">{money_of(pnl, old) if pnl is not None else "—"}</td>') if marks is not None else ""
        lrows += (f'<tr><td class="c" title="{e(x.get("symbol"))}">{e(contract(x.get("symbol"), x.get("short")))}</td><td class="r" data-l="Qty">{e(x.get("qty"))}</td>'
                  f'<td class="r" data-l="Entry">{num(x.get("entry"))}</td>{now_td}<td>{e(strategies.codename(lg.get("strategy_id")) or lg.get("strategy_id"))}</td>'
                  f'<td class="muted" data-l="Since">{entry_when(x.get("entry_ts"), today)}</td></tr>')
    legs_box = ('<div class="box"><h4>OPEN POSITIONS</h4><div class="tbl legs"><table><tr><th>Contract</th><th class="r">Qty</th><th class="r">Entry</th>'
                + ('<th class="r">Price now</th><th class="r">P&amp;L</th>' if marks is not None else "") + f'<th>Strategy</th><th>Since</th></tr>{lrows}</table></div>'
                + (f'<p class="foot pad">{e(_no_prices_note(d.get("app_version")))}</p>' if marks is None and is_today else "") + '</div>'
                if lrows else '<div class="box"><h4>OPEN POSITIONS</h4><p class="empty">No open positions.</p></div>')
    # ── FLEET_ADMIN_IN_LICENSE_20261130 ── (TD-136) no admin box: Pause / channel switch / Remove are on License Admin
    feed = _feed(events, {key: d["label"]}, "", "TODAY ON THIS MACHINE")
    body = head + kp + note_html + f'<div class="grid2"><div>{strat}<div class="mt"></div>{legs_box}</div>{feed}</div>'
    return layout(d["label"], body, user, "/", live=True, badge=badge, partial=partial)


# ── SUPPORT_DOOR_20261214 ── (TD-176 piece 6) one machine's Support page ──────────────────────────
SUPPORT_TABS = [("health", "Health"), ("logs", "Logs"), ("settings", "Settings"), ("actions", "Actions"), ("audit", "Audit")]
_ERR_LINE = re.compile(r"ERROR|CRITICAL|Traceback|Exception|\[ERR", re.I)
# ── SUPPORT_UX_20261215 ── (TD-221) a Support menu, one answer at a time, simple Logs, readable Settings, named audit
_AUDIT_WORDS = {"support_ask": "asked", "support_result": "answered", "support_switch": "remote support switch",
                "support_token_new": "new token", "support_token_revoke": "token revoked", "fleet_add": "added to the fleet",
                "fleet_remove": "removed from the fleet", "fleet_relay": "Telegram relay", "fleet_enabled": "machine switch"}


def _codename(sid: str) -> str:
    try:
        import strategies as _s
        return _s.CODENAMES.get(sid, "")
    except Exception:
        return ""


def _pre(obj: Any, limit: int = 200_000) -> str:
    txt = obj if isinstance(obj, str) else json.dumps(obj, indent=1, default=str, ensure_ascii=False)
    if len(txt) > limit:
        txt = txt[:limit] + "\n… (cut)"
    return f'<pre class="log">{e(txt)}</pre>'


def _val(v: Any) -> str:
    return "—" if v is None else (str(v) if isinstance(v, (str, int, float, bool)) else json.dumps(v, default=str))


def _flat(obj: Any, prefix: str = "") -> List[tuple]:
    """Nested config → [(dotted.path, value)] in file order."""
    out: List[tuple] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out += _flat(v, f"{prefix}{k}.")
    elif isinstance(obj, list) and obj and all(isinstance(x, (dict, list)) for x in obj):
        for i, v in enumerate(obj):
            out += _flat(v, f"{prefix}{i}.")
    else:
        out.append((prefix[:-1], obj))
    return out


def _state_mark(r: Dict[str, Any]) -> str:
    st = r.get("status")
    if st == "pending":
        return "⏳"
    if st == "expired":
        return "⌛"
    return "✓" if (r.get("result") or {}).get("ok") else "✗"


def refusal_hint(kind: Any, error: Any) -> str:
    """── ACTIONS_ANSWER_20261216 ── (DEF-193, shipped in FLEET_APP_SUPPORT_20261216) a restart / update / roll-back the machine refused for want of the
    confirmation (LIVE legs open, market hours) says how to go ahead: the machine's words ("send confirm: true") are
    written for the scalp-support command."""
    if kind in ("restart", "update", "rollback") and "confirm" in str(error or ""):
        return "To go ahead anyway, tick the box beside its button and press it again."
    return ""


def health_points(d: Any, now: float) -> List[tuple]:
    """── UI_FLEET_20261225 ── (TD-358, finding 25) a machine's health answer (backend/app/monitor/support.py do_health) as a short list of
    (is it fine, one line of words), what is wrong first. What the machine does not say (an older app, a desktop without backups) is left
    out; every value is a machine's, so any type may come and none may break the page."""
    d = d if isinstance(d, dict) else {}
    sub = lambda k: d[k] if isinstance(d.get(k), dict) else {}  # noqa: E731
    out: List[tuple] = []
    at = datetime.fromtimestamp(float(now), IST)

    def day(v: Any, fmt: str = "%Y-%m-%d") -> Optional[datetime]:
        try:
            x = datetime.strptime(str(v), fmt)
            return x.replace(tzinfo=IST) if x.tzinfo is None else x.astimezone(IST)
        except ValueError:
            return None

    up = _fnum(d.get("uptime_s"))
    if d.get("version") or up is not None:
        run = "" if up is None else f", running for {int(up // 86400)} days" if up >= 172800 else f", running for {int(up // 3600)} h {int(up % 3600 // 60)} min"
        out.append((True, "The app answered" + (f': v{d["version"]}' if d.get("version") else "") + run))
    kite = sub("kite")
    if kite.get("trade_ready"):
        out.append((True, "Kite is logged in and can trade"))
    elif kite and kite_attention_due(None, now):   # before 08:30 and at weekends it is normal that Kite has ended the session
        out.append((False, "Kite is logged in, but trading is off" if kite.get("logged_in") else "Kite is not logged in: this machine cannot take trades"))
    live = sub("live")
    if live.get("error"):
        out.append((False, f'The app could not build its numbers: {str(live["error"])[:200]}'))
    elif _fnum(live.get("open_legs")) is not None:
        n = int(_fnum(live["open_legs"]) or 0)
        names = [str(strategies.codename(x.get("id")) or x.get("codename") or x.get("id")) for x in (live.get("strategies") or [])
                 if isinstance(x, dict) and _fnum(x.get("open_legs"))] if isinstance(live.get("strategies"), list) else []
        a, b = _fnum(live.get("realised")), _fnum(live.get("unrealised"))
        out.append((True, (f'{n} open leg{"" if n == 1 else "s"}' if n else "No open legs") + (f' ({", ".join(names)})' if names else "")
                    + (f", MTM today {inr(a + b)}" if a is not None and b is not None else "")))
    lic = sub("license")
    end, grace = day(lic.get("expires_at")), _fnum(lic.get("grace_days_left"))
    left = (end.date() - at.date()).days if end else None
    if end is not None and left is not None:
        when = f"{end.day} {end:%b %Y}"
        out.append((True, f"Licence valid until {when}") if left > 7 else
                   (False, f"The licence ended on {when}" if left < 0 else f'The licence ends on {when}, {"today" if not left else "tomorrow" if left == 1 else f"in {left} days"}'))
    if grace is not None and grace < 2 and (left is None or left - grace > 0.5):   # the licence's own end near: said above
        out.append((False, f"The licence server was not reached for days: without it the app stops in {grace:g} days"))
    disk = sub("disk")
    free, total = _fnum(disk.get("free_gb")), _fnum(disk.get("total_gb"))
    if free is not None:
        size = (f"{free:.1f}" if free < 10 else f"{free:.0f}") + " GB free" + (f" of {total:.0f} GB" if total else "")
        out.append((free >= 5, f"Disk: {size}" if free >= 5 else f"Disk almost full: {size}"))
    bk = sub("last_backup")
    made = day(bk.get("at"), "%Y-%m-%dT%H:%M:%S%z")
    if bk.get("state") == "failed":
        out.append((False, f'The last backup failed: {str(bk.get("message") or "no reason given")[:200]}'))
    elif bk.get("state") == "ok" and made:
        fresh, off = now - made.timestamp() < 2 * 86400, bk.get("offsite") if isinstance(bk.get("offsite"), dict) else {}
        out.append((fresh, ("Last backup: " if fresh else "The last backup is old: ") + f"{made.day} {made:%b %H:%M}"))
        if off.get("state") == "failed":
            out.append((False, f'The copy of the backup on the backup server failed: {str(off.get("message") or "no reason given")[:200]}'))
    upd = sub("vps_update")
    if upd.get("state") in ("failed", "rolled_back"):
        out.append((False, f'The last update did not go through: {str(upd.get("message") or "no reason given")[:200]}'))
    wait = _fnum(d.get("outbox_unsent"))
    if wait is not None and wait > 50:   # a few are always on their way
        out.append((False, f"{int(wait)} reports wait to be sent to this portal"))
    if isinstance(d.get("last_errors"), list):
        n = len(d["last_errors"])
        out.append((not n, f'{n}{" or more" if n >= 20 else ""} error{"" if n == 1 else "s"} in today\'s log' if n else "No errors in today's log"))   # it sends its last 20
    return sorted(out, key=lambda x: x[0])


def _support_result(r: Dict[str, Any], now: float) -> str:
    st = r.get("status")
    who = f'{e(r["by"])}{" via Claude / CLI" if r.get("via") == "cli" else ""}'
    if st == "pending":
        return (f'<div class="rbox"><div class="warnbox">⏳ <b>{e(r["summary"])}</b> · asked {ago(r["created"], now)} by {who} · '
                f'waiting for the machine (it calls in every 5–30 s)</div></div>')
    if st == "expired":
        return (f'<div class="rbox"><div class="warnbox bad">⌛ <b>{e(r["summary"])}</b> · asked {hms(r["created"])} by {who} · '
                f'the machine did not answer within 10 minutes (off? remote support switched off?)</div></div>')
    res = r.get("result") or {}
    head = f'<div class="rhead"><b>{e(r["summary"])}</b><span class="muted"> · {hms(r.get("result_at"))} IST · by {who}</span></div>'
    if not res.get("ok"):
        hint = refusal_hint(r.get("kind"), res.get("error"))   # ── ACTIONS_ANSWER_20261216 ── (DEF-193)
        return (f'<div class="rbox">{head}<div class="warnbox bad">✗ {e(res.get("error") or "failed")}'
                + (f'<div class="muted small">{e(hint)}</div>' if hint else "") + '</div></div>')
    d = res.get("data") or {}
    k = r["kind"]
    if k == "logs":
        if "days" in d:
            rows = "".join(f'<tr><td>{e(x.get("file"))}</td><td class="r">{int(x.get("size_bytes") or 0):,}</td></tr>' for x in d["days"])
            return f'<div class="rbox">{head}<div class="tbl"><table><tr><th>Log file</th><th class="r">Bytes</th></tr>{rows}</table></div></div>'
        lines = d.get("lines") or []
        meta = (f'{e(d.get("file"))} · {int(d.get("matched") or 0):,} of {int(d.get("total_lines") or 0):,} lines'
                + (f' · the last {len(lines)} shown' if d.get("truncated") else "") + (" · no such file" if d.get("missing") else ""))
        body = "".join((f'<b class="bad">{e(ln)}</b>\n' if _ERR_LINE.search(ln) else e(ln) + "\n") for ln in lines)
        return (f'<div class="rbox">{head}<div class="muted small">{meta} · newest at the bottom</div>'
                f'<pre class="log" data-tail>{body or "(no lines)"}</pre></div>')
    if k == "health":
        kv = "".join(f'<b>{e(kk)}</b><span>{e(json.dumps(v, default=str) if isinstance(v, (dict, list)) else v)}</span>'
                     for kk, v in d.items() if kk not in ("last_errors",))
        # ── UI_FLEET_20261225 ── (TD-358, finding 25) the points first; the raw answer and the error lines are folded away beneath
        errs = [str(x) for x in d["last_errors"]] if isinstance(d.get("last_errors"), list) else []
        rid = e(str(r.get("id")))
        points = "".join(f'<li class="hp {"ok" if ok else "bad"}"><b>{"✓" if ok else "✗"}</b><span>{e(t)}</span></li>' for ok, t in health_points(d, r.get("result_at") or now))
        return (f'<div class="rbox">{head}' + (f'<ul class="hps">{points}</ul>' if points else "")
                + (f'<details class="hist" data-k="err:{rid}"><summary>The error lines ({len(errs)})</summary>{_pre(strategies.say(chr(10).join(errs)))}</details>' if errs else "")
                + f'<details class="hist" data-k="raw:{rid}"><summary>Everything the machine sent</summary><div class="kv">{strategies.say(kv)}</div></details></div>')
    if k == "set":
        return (f'<div class="rbox">{head}<div class="warnbox ok">✓ {e(d.get("setting"))}: {e(_val(d.get("before")))} → '
                f'<b>{e(_val(d.get("after")))}</b>{" · clamped to the licence cap" if d.get("clamped") else ""}'
                + (f' · backup {e(d.get("backup"))}' if d.get("backup") else "") + "</div></div>")
    if k == "restart":
        return (f'<div class="rbox">{head}<div class="warnbox ok">✓ restarting · boot {e(d.get("boot_id"))} exits in {e(d.get("exits_in_s"))} s'
                f' · open LIVE legs: {e(d.get("open_live_legs"))} · {e(d.get("supervised"))}</div></div>')
    if k in ("update", "rollback"):   # ── REMOTE_UPDATE_20261216 ──
        verb = "update" if k == "update" else "roll-back"
        return (f'<div class="rbox">{head}<div class="warnbox ok">✓ {verb} v{e(d.get("from_version"))} → <b>v{e(d.get("to_version"))}</b>'
                f' asked · the updater starts in {e(d.get("starts_in_s"))} s, then the app restarts (a few minutes); the version'
                f' on the Fleet page changes when it is back · open LIVE legs: {e(d.get("open_live_legs"))}</div></div>')
    if k == "settings":
        return f'<div class="rbox">{head}{_pre(d)}</div>'
    return f'<div class="rbox">{head}{_pre(d)}</div>'


def _update_box(d, csrf: str, act: str, min_version: Optional[str], is_vps) -> str:
    """── REMOTE_UPDATE_20261216 ── (TD-255) Support → Actions: update a VPS to Min App Ver, or roll it back (the app checks again)."""
    ver = d.get("app_version")
    if is_vps is False:
        return ('<div class="box"><h4>UPDATE THE APP</h4><div class="pad"><p class="muted small">This machine runs the desktop app '
                f'(v{e(ver or "?")}): it updates from its own Update banner when Min App Ver asks for it.</p></div></div>')
    behind = out_of_date(ver, min_version)
    state = (f'runs <b>v{e(ver or "?")}</b> · Min App Ver <b>v{e(min_version or "?")}</b>'
             + (' · <span class="tag t-warn">update available</span>' if behind else " · up to date"))
    tick = ('<label class="chk"><input type="checkbox" name="confirm" value="1"> also in market hours / with LIVE positions open'
            '</label>')
    upd = (f'<form class="filters keep" method="post" action="{act}">{csrf}<input type="hidden" name="kind" value="update">{tick}'
           f'<button class="p">Update to v{e(min_version)} and restart</button></form>' if behind else "")
    back = (f'<form class="filters keep" method="post" action="{act}">{csrf}<input type="hidden" name="kind" value="rollback">{tick}'
            '<button class="danger">Roll back to the previous version</button></form>')
    return (f'<div class="box"><h4>UPDATE THE APP <span class="muted">VPS</span></h4><div class="pad"><p>{state}</p>{upd}{back}'
            '<p class="muted small">The server downloads the release, checks its signature, installs it beside the running '
            'one, restarts and checks health; it goes back by itself if the new version does not come up. The version offered '
            'is Min App Ver (License Admin). Refused in market hours (Mon–Fri 09:00–15:50 IST) or with a LIVE leg open unless '   # ── MARKET_CLOCK_20261224 ── the close + 5 min (was 15:35)
            'ticked.' + ("" if is_vps else " This app does not say whether it is a VPS: a desktop app refuses.")
            + '</p></div></div>')


def _results_box(reqs, now: float, empty: str) -> str:
    """The newest request in full; the earlier ones folded away, one line each (each keyed so a refresh keeps it open)."""
    if not reqs:
        return f'<div class="box"><p class="empty">{empty}</p></div>'
    newest, older = reqs[0], reqs[1:]
    out = f'<div class="box">{_support_result(newest, now)}</div>'
    if older:
        items = "".join(f'<details class="hitem" data-k="r:{e(str(r.get("id")))}"><summary>{_state_mark(r)} {e(r["summary"])}<span class="muted"> · '
                        f'{hms(r.get("result_at") or r["created"])} IST · {e(r["by"])}</span></summary>{_support_result(r, now)}</details>'
                        for r in older)
        out += f'<details class="hist" data-k="hist"><summary>Earlier requests ({len(older)})</summary>{items}</details>'
    return out


def _day_options(now: float, current: str = "") -> str:
    from datetime import timedelta
    today = datetime.fromtimestamp(now, IST).date()
    sel = lambda v: " selected" if v == current else ""  # noqa: E731
    opts = [f'<option value=""{sel("")}>Today</option>',
            f'<option value="{(today - timedelta(days=1)).isoformat()}"{sel((today - timedelta(days=1)).isoformat())}>Yesterday</option>']
    listed = {"", (today - timedelta(days=1)).isoformat(), "backend"}
    for i in range(2, 10):
        day = today - timedelta(days=i)
        listed.add(day.isoformat())
        opts.append(f'<option value="{day.isoformat()}"{sel(day.isoformat())}>{day.strftime("%a %d %b")}</option>')
    if current and current not in listed:   # an older day read before stays pickable
        opts.append(f'<option value="{e(current)}" selected>{e(current)}</option>')
    opts.append(f'<option value="backend"{sel("backend")}>backend.log (the process log)</option>')
    return "".join(opts)


def _logs_form(csrf: str, act: str, now: float, last: Optional[Dict[str, Any]] = None) -> str:
    """── SUPPORT_UX3_20261215 ── the form remembers the last read: its values are the defaults, so the live refresh
    keeps them and the next read starts from them (DEF-168)."""
    last = last or {}
    day = str(last.get("day") or "")
    show = "errors" if last.get("errors") else "all"
    tail = str(last.get("tail") or "400")
    sel = lambda c: " selected" if c else ""  # noqa: E731

    def quick(label, **fields):
        hidden = "".join(f'<input type="hidden" name="{k}" value="{e(str(v))}">' for k, v in fields.items())
        return f'<form class="inline" method="post" action="{act}">{csrf}<input type="hidden" name="kind" value="logs">{hidden}<button class="btn">{label}</button></form>'
    quicks = (quick("Errors today", show="errors") + quick("Last 400 lines today", tail="400")
              + quick("Market open 09:15–09:30", **{"from": "09:15", "to": "09:30"}) + quick("Errors yesterday", day="yesterday", show="errors")
              + quick("List log days", list="1"))
    lines = "".join(f'<option value="{t}"{sel(tail == t)}>{lbl}</option>' for t, lbl in (("100", "100"), ("400", "400"), ("1000", "1,000"), ("5000", "5,000")))
    return (f'<div class="box"><h4>READ A LOG</h4><div class="pad"><div class="quick">{quicks}</div>'
            f'<form class="filters keep" method="post" action="{act}">{csrf}<input type="hidden" name="kind" value="logs">'
            f'<label>Day<select name="day">{_day_options(now, day)}</select></label>'
            f'<label>Show<select name="show"><option value="all"{sel(show == "all")}>All lines</option><option value="errors"{sel(show == "errors")}>Errors only</option></select></label>'
            f'<label class="wide">Containing (optional, regex, any case)<input name="grep" value="{e(str(last.get("grep") or ""))}" placeholder="VET · GTT · order 2512" maxlength="200"></label>'
            f'<label>From<input name="from" type="time" step="60" value="{e(str(last.get("from") or ""))}"></label>'
            f'<label>To<input name="to" type="time" step="60" value="{e(str(last.get("to") or ""))}"></label>'
            f'<label>Lines<select name="tail">{lines}</select></label>'
            '<button class="p">Read log</button></form>'
            '<p class="muted small">The newest matching lines are shown (up to the count chosen), newest at the bottom; error lines in red. '
            'The form keeps your last read.</p></div></div>')


def _pget(obj: Any, dotted: str) -> Any:
    cur = obj
    for seg in str(dotted).split("."):
        if isinstance(cur, list) and seg.isdigit():
            cur = cur[int(seg)] if int(seg) < len(cur) else None
        elif isinstance(cur, dict):
            cur = cur.get(seg)
        else:
            return None
        if cur is None:
            return None
    return cur


def _vtype_of(v: Any, ctl: Optional[Dict[str, Any]] = None) -> str:
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, (dict, list)):
        return "json"
    if v is None and ctl:
        return {"number": "float" if isinstance(ctl.get("step"), float) else "int", "bool": "bool", "json": "json"}.get(ctl["ctl"], "str")
    return "str"


def _cond_ok(cfg: Any, atoms: Any) -> bool:
    """── SUPPORT_ONE2ONE_20261215 ── the page's show / disable conditions, judged on the file's values (app.js judges the
    same lists live, on the form's values): an AND-list of [path, op, value?, default?]; ["or", [list, list]] is any-of."""
    if atoms is True:
        return True
    for a in atoms or []:
        if a[0] == "or":
            if not any(_cond_ok(cfg, alt) for alt in a[1]):
                return False
            continue
        v = _pget(cfg, a[0])
        if v in (None, "") and len(a) > 3:
            v = a[3]
        op = a[1]
        x = a[2] if len(a) > 2 else None
        try:
            n = float(v) if v not in (None, "", True, False) else (1.0 if v is True else 0.0)
        except (TypeError, ValueError):
            n = 0.0
        truthy = v not in (None, False, "", 0, "false", "0")
        sv = str(v if v is not None else "")
        if op == "truthy":
            r = truthy
        elif op == "falsy":
            r = not truthy
        elif op == "eq":
            r = sv == str(x)
        elif op == "ne":
            r = sv != str(x)
        elif op in ("gt", "ge", "lt", "le"):
            r = {"gt": n > float(x), "ge": n >= float(x), "lt": n < float(x), "le": n <= float(x)}[op]
        else:
            r = True
        if not r:
            return False
    return True


SUB_RE = re.compile(r"\{(\w+)\}")   # {lots} in a suffix / {id} in a per-leg label
MODE_TEXT = {"OFF": "⏸ Off", "PAPER": "🧪 Paper", "LIVE": "🟢 Live", "PAPER_LIVE": "🧪+🟢 Paper+Live"}   # the app's ModeToggle words


def _ctl(c: Dict[str, Any], cfg: Any) -> str:
    """One control of the mirrored Settings page, bound to its config path (f.<path>; t.<path> says the type). The app's
    toggles (Mode, Trade Side) are segmented buttons; a list pick (Entry Conditions) is one button per option behind a
    JSON field; a disabled rule rides on data-dis (judged here for the first paint, by app.js afterwards)."""
    path = c["path"]
    cur = _pget(cfg, path)
    if cur is None and "default" in c:
        cur = c["default"]
    vt = c.get("vtype") or _vtype_of(cur, c)
    n = e(path)
    t = f'<input type="hidden" name="t.{n}" value="{vt}">'
    kind = c["ctl"]
    dis = c.get("dis")
    off = dis is True or (dis is not None and _cond_ok(cfg, dis))
    d = " disabled" if off else ""
    if kind in ("mode", "seg"):
        opts = [[m, MODE_TEXT.get(m, m)] for m in c["options"]] if kind == "mode" else c["options"]
        curs = "" if cur is None else str(cur)
        o = "".join(f'<label class="segb {e(str(v))}"><input type="radio" name="f.{n}" value="{e(str(v))}"{" checked" if str(v) == curs else ""}{d}>'
                    f'{e(str(lbl))}</label>' for v, lbl in opts)
        h = f'<span class="seg{" mode" if kind == "mode" else ""}">{o}</span>{t}'
    elif kind == "select":
        curs = ("true" if cur else "false") if vt == "bool" else ("" if cur is None else str(cur))
        o = "".join(f'<option value="{e(str(v))}"{" selected" if str(v) == curs else ""}>{e(str(lbl))}</option>' for v, lbl in c["options"])
        h = f'<select name="f.{n}"{d}>{o}</select>{t}'
    elif kind == "number":
        attrs = "".join(f' {k}="{c[k]}"' for k in ("min", "max", "step") if k in c)
        if "step" not in c and vt == "float":
            attrs += ' step="any"'
        h = f'<input type="number" name="f.{n}" value="{e(_val(cur)) if cur is not None else ""}"{attrs}{d}>{t}'
    elif kind == "bool":
        h = f'<input type="checkbox" name="f.{n}" value="true"{" checked" if cur else ""}{d}><input type="hidden" name="f.{n}" value="false"{d}>{t}'
        if c.get("text"):
            h = f'<label class="chk">{h} {e(c["text"])}</label>'
    elif kind == "multi":
        sel = [str(x) for x in (cur if isinstance(cur, list) else [])]
        o = "".join(f'<label class="segb"><input type="checkbox" data-opt="{e(str(v))}"{" checked" if str(v) in sel else ""}{d}>{e(str(lbl))}</label>'
                    for v, lbl in c["options"])
        h = (f'<span class="seg multi" data-multi="1">{o}<input type="hidden" name="f.{n}" value="{e(json.dumps(sel))}"{d}></span>'
             f'<input type="hidden" name="t.{n}" value="json">')
    elif kind == "json":
        h = (f'<input type="text" class="wide" name="f.{n}" value="{e(json.dumps(cur) if cur is not None else "")}" '
             f'placeholder="{e(c.get("hint", ""))}"{d}>{t}')
    else:
        h = f'<input type="text" name="f.{n}" value="{e("" if cur is None else str(cur))}"{d}>{t}'   # text / time
    if c.get("suffix"):
        sfx = SUB_RE.sub(lambda m: _val(_pget(cfg, m.group(1))), c["suffix"])
        h += f' <span class="muted small">{e(sfx)}</span>'
    if dis is not None and dis is not True:
        h = f'<span class="dz" data-dis=\'{e(json.dumps(dis))}\'>{h}</span>'
    return h


def _field_html(f: Dict[str, Any], cfg: Any) -> str:
    parts = [_ctl(c, cfg) for c in f["ctls"]]
    ctls = " <span class=\"muted small\">to</span> ".join(parts) if len(parts) == 2 and all(c["ctl"] == "time" for c in f["ctls"]) else " ".join(parts)
    if not parts and f.get("text"):
        ctls = f'<span class="muted small">{e(f["text"])}</span>'   # a field that only says something (the app shows a sentence)
    if any(c["ctl"] == "mode" for c in f["ctls"]):
        ctls += ' <label class="chk"><input type="checkbox" name="confirm" value="1"> confirm (LIVE)</label>'
    when = f.get("when")
    w = f' data-when=\'{e(json.dumps(when))}\'{"" if _cond_ok(cfg, when) else " hidden"}' if when else ""
    return (f'<div class="mfield{" ind" if f.get("indent") else ""}"{w}><div class="ml"><b>{e(f["label"])}</b>'
            + (f'<div class="mh">{e(f["helper"])}</div>' if f.get("helper") else "") + f'</div><div class="mc">{ctls}</div></div>')


def _repeat_html(it: Dict[str, Any], cfg: Any) -> str:
    """A field the app draws once per element of a list (TSG legs: one premium cap per leg, labelled from the leg)."""
    out = ""
    for i, el in enumerate(_pget(cfg, it["over"]) or []):
        if not isinstance(el, dict):
            continue
        label = SUB_RE.sub(lambda m: _val(el.get(m.group(1))), it["label"])
        helper = it["helper"].get(str(el.get("action") or ""), it["helper"].get("*", "")) if isinstance(it.get("helper"), dict) else it.get("helper", "")
        c = dict(it["ctl"])
        c["path"] = c["path"].replace("{i}", str(i))
        out += _field_html({"label": label, "helper": helper, "ctls": [c]}, cfg)
    return out


def _grid_html(g: Dict[str, Any], cfg: Any) -> str:
    head = "".join(f"<th>{e(h)}</th>" for h in g["head"])
    rows = ""
    for r in g["rows"]:
        cells = f'<td class="{e(r.get("cls", ""))}"><b>{e(r["label"])}</b></td>'
        if r.get("side"):
            leg = _pget(cfg, r["side"]) or {}
            act = str(leg.get("action") or "")
            cells += f'<td class="{"sell" if act == "SELL" else "buy"}">{"S" if act == "SELL" else "B"}·{e(str(leg.get("opt_type") or ""))}</td>'
        for c in r["cells"]:
            if "text" in c:
                cells += f'<td class="muted small">{e(c["text"])}</td>'
            else:
                h = _ctl(c, cfg)
                if c.get("unit"):
                    h += _ctl({"ctl": "select", "path": c["unit"]["path"], "options": c["unit"]["options"], "dis": c.get("dis")}, cfg)
                cells += f'<td><div class="mpair">{h}</div></td>'
        rows += f"<tr>{cells}</tr>"
    return f'<div class="tbl mgrid"><table><tr>{head}</tr>{rows}</table></div>'


def _mode_cls(mode: Any) -> str:
    m = str(mode or "").upper()
    return "live" if m in ("LIVE", "PAPER_LIVE") else "off" if m in ("", "OFF") else "paper"


def _mode_label(mode: Any) -> str:
    m = str(mode or "OFF").upper()
    return "PAPER+LIVE" if m == "PAPER_LIVE" else m


def _rail(sids: List[str], cfgs: Dict[str, Any], pick: str, mode_key: str, href: str) -> str:
    """── SUPPORT_RAIL_20261215 ── the app's Settings rail: one row per strategy in the app's order (accent bar, mode
    dot, name, id · codename · mode); switched-off ones fold into Others from two up, as the app does."""
    def row(sid: str) -> str:
        cfg = cfgs.get(sid) or {}
        name, _sub = support_schema.META.get(sid) or [sid, ""]
        mode = cfg.get(mode_key)
        ac = support_schema.ACCENT.get(sid, "#7c6cf0")
        code = _codename(sid)
        return (f'<a class="sr{" on" if sid == pick else ""}" data-sid="{e(sid)}" href="{href}&s={e(sid)}"><span class="bar"></span>'
                f'<span class="dot {_mode_cls(mode)}"></span><span class="txt"><span class="nm">{e(name)}</span>'
                f'<span class="sub">{e(sid)}{(" · " + e(code)) if code else ""} · {e(_mode_label(mode))}</span></span></a>')
    off = [s for s in sids if _mode_cls((cfgs.get(s) or {}).get(mode_key)) == "off"]
    shown, others = (sids, []) if len(off) < 2 else ([s for s in sids if s not in off], off)
    out = "".join(row(s) for s in shown)
    if others:
        out += (f'<details class="others" data-k="others"{" open" if pick in others else ""}><summary><span class="nm">Others</span>'
                f'<span class="sub">{len(others)} switched off</span></summary>{"".join(row(s) for s in others)}</details>')
    return f'<nav class="srail">{out}</nav>'


def _mirror(sid: str, cfg: Dict[str, Any], csrf: str, save_act: str, mode_key: str, modes: List[str]) -> str:
    """One strategy as the app's Settings page shows it, 1:1 (SUPPORT_ONE2ONE_20261215): the app's header (id chip, name,
    sub, mode chip, Save), then its groups, fields and tables in the app's order, the same fields shown, hidden or
    disabled on the same conditions, every value editable. Nothing the app's page does not show is drawn — the keys the
    page never shows stay in the file untouched. Save sends only what changed."""
    groups = support_schema.SCHEMA.get(sid) or [{"title": "Execution", "items": [
        {"kind": "field", "label": "Mode", "helper": "OFF = no entry · PAPER = simulated · LIVE = real orders.",
         "ctls": [{"ctl": "mode", "options": list(modes), "path": mode_key}]}]}]
    body = ""
    for g in groups:
        items = ""
        for it in g["items"]:
            if it["kind"] == "field":
                items += _field_html(it, cfg)
            elif it["kind"] == "grid":
                items += _grid_html(it, cfg)
            elif it["kind"] == "repeat":
                items += _repeat_html(it, cfg)
            else:
                items += f'<p class="mnote">{e(it["text"])}</p>'
        when = g.get("when")
        w = f' data-when=\'{e(json.dumps(when))}\'{"" if _cond_ok(cfg, when) else " hidden"}' if when else ""
        body += f'<div class="mgroup"{w}><div class="mtitle">{e(g["title"])}</div>{items}</div>'
    name, sub = support_schema.META.get(sid) or [sid, ""]
    code = _codename(sid)
    mode = cfg.get(mode_key)
    return (f'<form class="mir keep" method="post" action="{save_act}">{csrf}<input type="hidden" name="strategy" value="{e(sid)}">'
            f'<div class="box"><div class="mhead2"><div class="mhl"><span class="idchip">{e(sid)}</span><b class="nm">{e(name)}</b>'
            f'<span class="muted small">{e(sub)}{(" · " + e(code)) if code else ""}</span></div>'
            f'<div class="mhr"><span class="modechip {_mode_cls(mode)}">{e(_mode_label(mode))}</span><button class="p">Save changes</button></div></div>'
            f'<div class="pad mcols">{body}</div></div></form>')


def _settings_view(key: str, csrf: str, act: str, sreq: Optional[Dict[str, Any]], setres: Any, now: float,
                   refreshing: bool = False, pick: Optional[str] = None) -> str:
    """The Settings tab laid out as the app's Settings page (SUPPORT_RAIL_20261215): the global switch on top, then
    the app's rail of strategies on the left and ONE strategy's settings on the right (?s=<id>; default the first
    strategy in the app's rail order that is not switched off), every value editable; the changes since the last read
    listed on top."""
    out = ""
    sets = setres if isinstance(setres, list) else ([setres] if setres else [])
    if sets:
        out += '<div class="box">' + "".join(_support_result(r, now) for r in sets) + "</div>"
    if sreq is None:
        return out + '<div class="box"><p class="empty">No settings read yet. Press Read settings.</p></div>'
    if sreq.get("status") == "pending":
        return out + ('<div class="box"><div class="rbox"><div class="warnbox">⏳ Reading the settings from the machine… '
                      f'(asked {ago(sreq["created"], now)}; it answers within 5–30 s)</div></div></div>')
    res = sreq.get("result") or {}
    if sreq.get("status") == "expired" or not res.get("ok"):
        return out + f'<div class="box">{_support_result(sreq, now)}</div>'
    d = res.get("data") or {}
    gc = d.get("global_config") or {}
    modes = d.get("mode_values") or ["OFF", "PAPER", "LIVE", "PAPER_LIVE"]
    mode_key = d.get("mode_key") or "trade_execution_mode"
    ent = d.get("entitlements") or {}
    allowed = ent.get("strategies") if isinstance(ent.get("strategies"), list) else None   # no list → everything, as the app does
    # ── SETTINGS_FRESH_20261216 ── (DEF-187) the date too when the answer is not from today
    _when = (hms(sreq.get("result_at")) if day_of(sreq.get("result_at")) == day_of(now)
             else dt(sreq.get("result_at")))
    asof = f'as of {_when} IST · v{e(d.get("version") or "?")} · {e(d.get("ui_level") or "")} user'
    trade_on = gc.get("trade_on")
    flip = "off" if trade_on else "on"
    base = act.rsplit("/", 1)[0]
    save_act = base + "/save"
    href = base + "?tab=settings"
    out += (f'<div class="box"><h4>GLOBAL <span class="muted">{asof}</span></h4><div class="pad srow">'
            f'<div>Trading switch: <b class="{"up" if trade_on else "bad"}">{"ON" if trade_on else "OFF"}</b>'
            f' <span class="muted small">(global trade_on — OFF stops new trades; open trades keep their stops and still exit)</span></div>'
            f'<form class="inline" method="post" action="{act}">{csrf}<input type="hidden" name="kind" value="set">'
            f'<input type="hidden" name="path" value="global.trade_on"><input type="hidden" name="value" value="{flip}">'
            f'<button class="{"danger" if trade_on else "btn"}">Turn {flip}</button></form>'
            f'<form class="inline" method="post" action="{act}">{csrf}<input type="hidden" name="kind" value="settings"><button class="btn">Read again</button></form>'
            '</div>'
            + ('<div class="pad"><div class="warnbox">⏳ reading the settings again from the machine (after a change; it answers within 5–30 s) — '
               'what is shown is the copy from before</div></div>' if refreshing else '')
            + '</div>')
    cfgs = {s: c for s, c in (d.get("strategies") or {}).items() if isinstance(c, dict)}
    hidden = [s for s in cfgs if allowed is not None and "*" not in allowed and s not in allowed]
    licensed = [s for s in cfgs if s not in hidden]
    order = {s: i for i, s in enumerate(support_schema.ORDER)}
    sids = sorted(licensed, key=lambda s: (order.get(s, 999), s))
    if sids:
        if pick not in sids:
            pick = next((s for s in sids if _mode_cls(cfgs[s].get(mode_key)) != "off"), sids[0])
        out += (f'<div class="slay">{_rail(sids, cfgs, pick, mode_key, href)}'
                f'<div class="sdetail">{_mirror(pick, cfgs[pick], csrf, save_act, mode_key, modes)}</div></div>')
    if hidden:
        out += (f'<p class="muted small">{len(hidden)} other strategy file{"s" if len(hidden) != 1 else ""} on the machine '
                f'{"are" if len(hidden) != 1 else "is"} not in this licence and {"are" if len(hidden) != 1 else "is"} not shown: '
                f'{e(", ".join(sorted(hidden)))}.</p>')

    def show(v: Any) -> str:
        return ("ON" if v else "OFF") if isinstance(v, bool) else _val(v)
    extra = ""
    if d.get("app_settings"):
        rows = _flat(d["app_settings"])
        extra += (f'<details class="hist" data-k="app"><summary>App settings ({len(rows)})</summary><div class="tbl"><table>'
                  + "".join(f'<tr><td>{e(humanize_app(k))}<div class="muted small">{e(k)}</div></td><td>{e(show(v))}</td></tr>' for k, v in rows)
                  + "</table></div></details>")
    if ent:
        extra += (f'<details class="hist" data-k="ent"><summary>Licence entitlements</summary><div class="tbl"><table>'
                  + "".join(f'<tr><td class="muted">{e(k)}</td><td>{e(show(v))}</td></tr>' for k, v in _flat(ent)) + "</table></div></details>")
    if extra:
        out += f'<div class="box mt"><h4>MACHINE</h4><div class="pad">{extra}</div></div>'
    out += ('<p class="muted small">Save changes sends only the fields you changed, one change at a time, each audited, backed up on the '
            'machine and shown to the user in a banner naming you. Lots are clamped to the licence cap on the machine; a LIVE mode needs the '
            'confirm box and a licence with live trading. A machine on an app older than 12.0.72 accepts the mode, lots and the trading '
            'switch only.</p>')
    return out


def humanize_app(k: str) -> str:
    return " · ".join(support_labels.humanize(p) for p in str(k).split("."))


def support_home(user, devs, latest: Dict[str, Any], now: float, badge: int = 0, partial: bool = False) -> str:
    """The Support menu: every machine with its version, switch and last request; open one."""
    trs = ""
    for d in devs:
        on = int(d.get("support_on", 1) if d.get("support_on") is not None else 1)
        r = latest.get(d["key"])
        last = (f'{_state_mark(r)} {e(strategies.say(r["summary"]))}<span class="muted"> · {hms(r.get("result_at") or r["created"])} IST · {e(r["by"])}</span>'
                if r else '<span class="muted">—</span>')
        trs += (f'<tr><td><a href="/machine/{e(d["key"])}/support"><b>{e(d["label"])}</b></a></td><td>v{e(d.get("app_version") or "?")}</td>'
                f'<td class="muted">{ago(d.get("last_seen"), now)}</td><td><b class="{"up" if on else "bad"}">{"ON" if on else "OFF"}</b></td>'
                f'<td>{last}</td><td><a class="btn" href="/machine/{e(d["key"])}/support">Open →</a></td></tr>')
    body = ('<div class="mhead"><div><h1>Support</h1><div class="meta">read a machine\'s logs, settings and health, change a setting, '
            'restart the app — the machine answers within 5–30 s; everything is audited</div></div></div>'
            + (f'<div class="box"><div class="tbl stack"><table><tr><th>Machine</th><th>App</th><th>Seen</th><th>Remote support</th>'
               f'<th>Last request</th><th></th></tr>{trs}</table></div></div>' if trs
               else '<div class="box"><p class="empty">No machine in the fleet yet.</p></div>'))
    return layout("Support", body, user, "/support", live=True, badge=badge, partial=partial)


# ── TG_COMMANDS_20261215 ── (TD-236) Support → Actions: link a Telegram account for the admins' group commands
def _tg_box(key, csrf, links) -> str:
    rows = "".join(f'<tr><td>{e(x.get("tg_name") or x["tg_user_id"])}</td><td class="muted">{dt(x["linked"])}</td>'
                   f'<td><form class="inline" method="post" action="/machine/{e(key)}/support/token">{csrf}'
                   f'<input type="hidden" name="action" value="tgunlink"><input type="hidden" name="tg_user_id" value="{e(x["tg_user_id"])}">'
                   '<button class="danger">Unlink</button></form></td></tr>' for x in links)
    return ('<div class="box mt"><h4>TELEGRAM COMMANDS <span class="muted">in the alerts channel or a private chat with '
            + e(tg_commands.bot_name()) + '</span></h4><div class="pad">'   # ── TG_CHANNEL_20261215 ──
            '<table class="small"><tr><td><code>/status</code></td><td>every machine · <code>/status vps</code> one machine</td></tr>'
            '<tr><td><code>/pause vps</code></td><td>no new trades (open trades keep their stops and still exit)</td></tr>'
            '<tr><td><code>/resume vps</code></td><td>new trades again</td></tr>'
            '<tr><td><code>/exitall vps</code></td><td>KILL every LIVE strategy: close all, check flat, switch to PAPER</td></tr>'
            '<tr><td><code>/help</code></td><td>this list, in Telegram</td></tr></table>'

            + (f'<div class="tbl"><table><tr><th>Your linked Telegram account</th><th>Linked</th><th></th></tr>{rows}</table></div>'
               if rows else '<p class="muted">No Telegram account is linked to you yet.</p>')
            + f'<form class="filters keep" method="post" action="/machine/{e(key)}/support/token">{csrf}'
            '<input type="hidden" name="action" value="tglink"><button class="btn">Get a link code</button></form>'
            '<p class="muted small">Send <code>/link CODE</code> to ' + e(tg_commands.bot_name()) + ' in a private chat within '
            '10 minutes. Only portal admins linked to Telegram are obeyed; /pause, /resume and /exitall ask first with a Yes '
            'button only a linked admin can press. In the private chat, type <code>/</code> to pick a command from the menu.</p>'
            '</div></div>')


def support_page(user, d, tab: str, reqs, audit_rows, tokens, strategies, now: float, badge: int = 0,
                 partial: bool = False, error: str = "", new_token: str = "", devs=(), sreq=None, setres=None, refreshing=False, pick=None,
                 link_code: str = "", tg_links=(), min_version: Optional[str] = None, is_vps=None) -> str:   # ── REMOTE_UPDATE_20261216 ──
    key = d["key"]
    is_admin = user["role"] == "admin"
    csrf = f'<input type="hidden" name="csrf" value="{e(user["csrf"])}">'
    act = f'/machine/{e(key)}/support/ask'
    on = int(d.get("support_on", 1) if d.get("support_on") is not None else 1)
    tabs = [t for t in SUPPORT_TABS if is_admin or t[0] == "health"]
    sub = '<nav class="subtabs">' + "".join(
        f'<a href="/machine/{e(key)}/support?tab={t}"{" class=on" if t == tab else ""}>{n}</a>' for t, n in tabs) + "</nav>"
    switch = ""
    if devs:
        opts = "".join(f'<option value="{e(x["key"])}"{" selected" if x["key"] == key else ""}>{e(x["label"])}</option>' for x in devs)
        switch = (f'<form class="inline switch keep" method="get" action="/support/go"><input type="hidden" name="tab" value="{e(tab)}">'
                  f'<label>Machine<select name="key">{opts}</select></label><button class="btn">Go</button></form>')
    head = (f'<div class="mhead"><div><a class="back" href="/support">← Support</a>'
            f'<h1>Support · {e(d["label"])}</h1><div class="meta">remote support <b>{"ON" if on else "OFF"}</b> on the machine'
            f' · seen {ago(d.get("last_seen"), now)} · v{e(d.get("app_version") or "?")} · {e(d.get("tier") or "")}'
            f' · <a href="/machine/{e(key)}">machine page →</a></div></div>{switch}</div>')
    # ── SUPPORT_SAVE_ERR_20261215 (DEF-173): the page's real address — a refused POST renders this page at /support/save or
    # /support/ask; app.js puts this address in the address bar and refreshes from it, so the live refresh keeps working.
    purl = f"/machine/{key}/support?tab={tab}" + (f"&s={pick}" if tab == "settings" and pick else "")
    head += f'<span id="pgurl" data-url="{e(purl)}" hidden></span>'
    notes = ""
    if not on:
        notes += ('<div class="warnbox bad">The user switched remote support off on this machine: every request is refused until '
                  'it is on again (Connections → Remote support).</div>')
    if error:
        notes += f'<div class="warnbox bad">✗ {e(error)}</div>'
    if link_code:   # ── TG_COMMANDS_20261215 ──
        notes += ('<div class="warnbox ok">Your Telegram link code — 10 minutes, once:<div class="tok">' + e(link_code)
                  + '</div><span class="muted">Send it to ' + e(tg_commands.bot_name()) + ' in a <b>private chat</b> (open the bot, '
                  'press Start): <code>/link ' + e(link_code) + '</code> — never in the channel or a group, where others '
                  'could use it.</span></div>')   # ── TG_CHANNEL_20261215 ──
    if new_token:
        notes += ('<div class="warnbox ok">Your new support token — shown once, copy it now:<div class="tok">' + e(new_token)
                  + '</div><span class="muted">' + ("Paste it into Scalp Fleet in Scriptable on your iPhone."   # ── FLEET_WIDGET_20261223 ──
                  if new_token.startswith("swt_") else
                  "On your Mac: <code>scalp-support token save " + e(new_token) + "</code>") + '</span></div>')
    form = ""
    results = ""
    if tab == "health":
        form = f'<form class="filters keep" method="post" action="{act}">{csrf}<input type="hidden" name="kind" value="health"><button class="p">Run health check</button></form>'
        results = _results_box(reqs, now, "No health check yet. Press Run health check; the answer appears here in a few seconds.")
    elif tab == "logs":
        last = next((r.get("args") for r in reqs if r.get("kind") == "logs" and not (r.get("args") or {}).get("list")), None)
        form = _logs_form(csrf, act, now, last)
        results = _results_box(reqs, now, "No log read yet. Pick a quick button above, or choose a day and press Read log.")
    elif tab == "settings":
        results = _settings_view(key, csrf, act, sreq, setres, now, refreshing, pick)   # ── SUPPORT_RAIL_20261215 ──
    elif tab == "actions":
        restart_box = (f'<div class="box"><h4>RESTART THE APP</h4><div class="pad"><form class="filters keep" method="post" action="{act}">{csrf}'
                       '<input type="hidden" name="kind" value="restart">'
                       '<label class="chk"><input type="checkbox" name="confirm" value="1"> also if LIVE positions are open</label>'
                       '<button class="danger">Restart the app</button></form>'
                       '<p class="muted small">systemd restarts it on a VPS; the relauncher on a laptop. Refused while a LIVE leg is open unless confirmed.</p></div></div>')
        form = (f'<details class="hist" data-k="bypath"><summary>Change any allow-listed setting by path (the Settings tab is the easy way)</summary>'
                f'<div class="box"><div class="pad"><form class="filters keep" method="post" action="{act}">{csrf}'
                '<input type="hidden" name="kind" value="set">'
                '<label>Strategy<input name="strategy" list="strats" placeholder="VET_V1" maxlength="20"></label>'
                '<label class="wide">Setting<input name="path" list="paths" placeholder="trade_execution_mode · quantity.lots · global.trade_on" maxlength="80"></label>'
                '<label>Value<input name="value" placeholder="PAPER · 2 · off" maxlength="20"></label>'
                '<label class="chk"><input type="checkbox" name="confirm" value="1"> I confirm (needed for LIVE)</label>'
                '<button class="p">Change</button></form></div></div></details>'
                '<datalist id="paths"><option value="trade_execution_mode"><option value="quantity.lots"><option value="lots"><option value="legs.0.lots">'
                '<option value="s1.main.lots"><option value="c1.sell.lots"><option value="ce_lots"><option value="global.trade_on"></datalist>')
        trs = "".join(f'<tr><td>{e(t.get("label") or "(no label)")}</td><td>{ {"read": "read only", "widget": "phone widget"}.get(t.get("scope"), "read and change") }</td>'   # ── DEBUG_LINK_20261215 / FLEET_WIDGET_20261223 ──
                      f'<td class="muted">{dt(t["created"])}</td>'
                      f'<td class="muted">{dt(t["last_used"]) if t.get("last_used") else "never"}</td>'
                      f'<td><form class="inline" method="post" action="/machine/{e(key)}/support/token">{csrf}<input type="hidden" name="action" value="revoke">'
                      f'<input type="hidden" name="token_id" value="{e(t["id"])}"><button class="danger">Revoke</button></form></td></tr>' for t in tokens)
        form += (f'<div class="box mt"><h4>YOUR SUPPORT TOKENS <span class="muted">for the scalp-support command (Claude uses it too)</span></h4>'
                 f'<div class="pad"><div class="tbl"><table><tr><th>Label</th><th>Can</th><th>Made</th><th>Last used</th><th></th></tr>{trs}</table></div>'
                 f'<form class="filters keep" method="post" action="/machine/{e(key)}/support/token">{csrf}<input type="hidden" name="action" value="new">'
                 '<label>Label<input name="label" placeholder="Anbu MacBook" maxlength="60"></label>'
                 '<label>Can<select name="scope"><option value="full">read and change</option>'   # ── DEBUG_LINK_20261215 ──
                 '<option value="read">read only (cloud Claude sessions)</option>'
                 '<option value="widget">phone widget (fleet summary only)</option></select></label><button class="btn">New token</button></form>'
                 '<p class="muted small">A token acts as you on every machine; it is shown once. Revoke it when a laptop is lost. '
                 'A read-only token reads logs, settings, health and alerts but can never change a setting or restart: '
                 'give that one to the cloud environment the "Debug with Claude" link opens. '
                 'A phone widget key shows the fleet summary on your iPhone and opens nothing else.</p></div></div>')
        form += _tg_box(key, csrf, tg_links)   # ── TG_COMMANDS_20261215 ──
        # ── ACTIONS_ANSWER_20261216 ── (DEF-193) the machine's answer sits right under the Update and Restart buttons; it
        # was drawn below the tokens and Telegram boxes, out of sight, so a refused update looked like nothing happened
        form = (_update_box(d, csrf, act, min_version, is_vps) + restart_box   # ── REMOTE_UPDATE_20261216 ──
                + '<div id="answers">' + _results_box(reqs, now, "No restart or change yet.") + '</div>' + form)
    if strategies and tab == "actions":
        form += '<datalist id="strats">' + "".join(f'<option value="{e(s)}">' for s in strategies) + "</datalist>"
    if tab == "audit":
        def detail(a):
            t = str(a.get("detail") or "")
            if t.startswith(key):
                t = t[len(key):].strip()
            return t or d["label"]
        trs = "".join(f'<tr><td class="muted">{dt(a["ts"])}</td><td><b>{e(a.get("username") or "")}</b></td>'
                      f'<td>{e(_AUDIT_WORDS.get(a["action"], a["action"]))}</td><td>{e(detail(a))}</td></tr>' for a in audit_rows)
        results = (f'<div class="box"><h4>{e(d["label"].upper())} · WHO DID WHAT</h4><div class="tbl stack"><table><tr><th>Time (IST)</th><th>Who</th>'
                   f'<th>What</th><th>Detail</th></tr>{trs}</table></div></div>'
                   if trs else '<div class="box"><p class="empty">Nothing recorded for this machine yet.</p></div>')
    body = head + sub + notes + form + results
    # ── SUPPORT_TOKEN_STAYS_20261215 ── (DEF-177) the page showing a new token (shown once) must not live-refresh: the refresh redrew it without the token within seconds
    return layout(f"Support · {d['label']}", body, user, "/support", live=not (new_token or link_code), badge=badge, partial=partial)


def _device_select(devs, current: str) -> str:
    opts = '<option value="">All machines</option>' + "".join(
        f'<option value="{e(d["key"])}"{" selected" if d["key"] == current else ""}>{e(d["label"])}</option>' for d in devs)
    return f'<label>Machine<select name="device">{opts}</select></label>'


# ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) a tick box per machine, one or several (none ticked = all): Day summary and Trades
def _device_ticks(devs, picked) -> str:
    return "".join(f'<label class="chk"><input type="checkbox" name="device" value="{e(d["key"])}"'
                   f'{" checked" if d["key"] in picked else ""}> {e(d["label"])}</label>' for d in devs)


# ── DEBUG_LINK_20261215 ── (TD-238) under an alert: the likely cause and fix (as on Telegram) and, for admins, "Debug with Claude"
def _alert_extra(user, labels, r) -> str:
    try:
        d = json.loads(r["data"]) if isinstance(r.get("data"), str) else (r.get("data") or {})
        dg = known_causes.diagnose(r["kind"], d if isinstance(d, dict) else {})
        out = ""
        if dg:
            out += (f'<div class="muted small">💡 Likely cause: {e(dg["cause"])}</div>'
                    f'<div class="muted small">🔧 Fix: {e(dg["fix"])}</div>')
        u = debug_link.url(labels.get(r["device_key"], "a machine"), r) if user.get("role") == "admin" and is_error(r) else None   # ── UI_FLEET_20261225 ── errors only
        if u:
            out += f'<div><a class="btn" href="{e(u)}" target="_blank" rel="noopener">🛠 Debug with Claude</a></div>'
        return out
    except Exception:
        return ""


def alerts_page(user, devs, rows, device, unacked_only, days, strategy: str = "", names=(),   # ── ALERT_STRATEGY_INFER_20261127 ──
                badge: int = 0, partial: bool = False) -> str:
    labels = {d["key"]: d["label"] for d in devs}
    day_opts = "".join(f'<option value="{n}"{" selected" if n == days else ""}>{n} day{"s" if n > 1 else ""}</option>'
                       for n in (1, 7, 30, 90))
    back = "/alerts?" + urlencode([(k, v) for k, v in (("device", device), ("unacked", "1" if unacked_only else ""), ("days", days), ("strategy", strategy)) if v])   # ── UI_FLEET_20261225 ──
    filt = (f'<form class="filters" data-auto method="get">{_device_select(devs, device)}'
            f'<label>Period<select name="days">{day_opts}</select></label>'
            + '<label>Strategy<select name="strategy"><option value="">All strategies</option>'
            + "".join(f'<option value="{e(n)}"{" selected" if n == strategy else ""}>{e(n)}</option>' for n in names)
            + '</select></label>'
            f'<label class="chk"><input type="checkbox" name="unacked" value="1"{" checked" if unacked_only else ""}> waiting only</label>'
            f'{SHOW}</form>{_got_all(user, rows, back)}')   # ── UI_FLEET_20261225 ──
    trs = []
    for r in rows:
        if r.get("ack_user"):
            ack = (f'<span class="acked"><b>✓ {e(r["ack_user"])}</b> {dt(r["ack_ts"])}</span>'
                   + (f'<br><span class="muted">{e(r["ack_note"])}</span>' if r.get("ack_note") else ""))
        elif r["kind"] == "SYSTEM_ALERT":
            ack = '<span class="muted">—</span>'
        else:
            ack = _got_it(user, r["id"], back, note=True)   # ── UI_FLEET_20261225 ── was "Ack"
        trs.append(f'<tr><td class="muted">{dt(r["ts"])}</td><td><b>{e(labels.get(r["device_key"], r["device_key"][:8]))}</b></td>'
                   f'<td><span class="chip k-{e(r["kind"])}">{e(r["kind"].replace("_", " "))}</span></td>'
                   f'<td>{e(r.get("codename") or "")}</td><td>{e(strategies.say(r.get("summary")))}{_alert_extra(user, labels, r)}</td><td>{ack}</td></tr>')
    table = (f'<div class="box"><div class="tbl stack"><table><tr><th>Time (IST)</th><th>Machine</th><th>Kind</th><th>Strategy</th>'
             f'<th>Message</th><th>Seen by</th></tr>{"".join(trs)}</table></div></div>' if trs
             else '<div class="box"><p class="empty">No alerts in this period.</p></div>')
    return layout("Alerts", '<h1>Alerts</h1>' + filt + table, user, "/alerts", live=True, badge=badge, partial=partial)


def trades_page(user, devs, legs, f, badge: int = 0, names=()) -> str:   # ── UI_FLEET_20261225 ── names: the strategies to pick from
    labels = {d["key"]: d["label"] for d in devs}
    opts = "".join(f'<option value="{e(s["id"])}"{" selected" if s["id"] == f["strategy"] else ""}>{e(s["name"])}</option>' for s in names)
    filt = (f'<form class="filters" data-auto method="get">{_device_ticks(devs, f["device"])}'   # ── FLEET_TRADES_MACHINES_20261215 ──
            f'<label>Strategy<select name="strategy"><option value="">All strategies</option>{opts}</select></label>'   # ── UI_FLEET_20261225 ── was a typed id
            f'<label>From<input type="date" name="from" value="{e(f["from"])}"></label>'
            f'<label>To<input type="date" name="to" value="{e(f["to"])}"></label>{SHOW}'
            f'<a href="/trades.csv?{urlencode(f, doseq=True)}">⬇ Download CSV</a></form>')   # ── FLEET_TRADES_MACHINES_20261215 ── every ticked machine
    trs, net, n_open = [], 0.0, 0
    for r in legs:
        x = r["data"]
        n_open += bool(x.get("open"))
        net += float(x.get("net") or 0) if not x.get("open") else 0
        trs.append(
            f'<tr><td class="muted">{e(r.get("day"))}</td><td data-l="In">{entry_when(x.get("entry_ts"), r.get("day"))}</td>'
            f'<td data-l="Out">{hms(x.get("exit_ts")) if x.get("exit_ts") else "open"}</td>'
            # ── UI_FLEET_20261225 ── (TD-358, finding 25) the code name and the contract in words; data-l / c / pl: the phone's cards
            f'<td><b>{e(labels.get(r["device_key"], r["device_key"][:8]))}</b></td><td>{e(strategies.codename(r.get("strategy_id")) or r.get("strategy_id"))}</td>'
            f'<td class="c" title="{e(x.get("symbol"))}">{e(contract(x.get("symbol"), x.get("short")))}</td><td class="r" data-l="Qty">{e(x.get("qty"))}</td>'
            f'<td class="r" data-l="Entry">{num(x.get("entry"))}</td><td class="r" data-l="Exit">{num(x.get("exit")) if x.get("exit") is not None else "—"}</td>'
            f'<td class="r pl">{money(x.get("net")) if not x.get("open") else "<span class=muted>open</span>"}</td>'
            f'<td class="muted">{e(x.get("reason") or "")}</td></tr>')
    head = (f'<div class="kgrid">{_kpi("Legs", str(len(legs)))}{_kpi("Open", str(n_open))}'
            f'{_kpi("Net of closed legs", money(net))}</div><div class="mt"></div>')
    table = (f'<div class="box"><div class="tbl legs"><table><tr><th>Day</th><th>In</th><th>Out</th><th>Machine</th><th>Strategy</th>'
             f'<th>Contract</th><th class="r">Qty</th><th class="r">Entry</th><th class="r">Exit</th>'
             f'<th class="r">Net</th><th>Reason</th></tr>{"".join(trs)}</table></div></div>' if trs
             else '<div class="box"><p class="empty">No live trades for these filters.</p></div>')
    note = ('<p class="foot">Read from each machine\'s trade tables (the same numbers as its Dashboard); '
            'net is after charges where the machine has them. In the order entered, oldest first.</p>')   # ── FLEET_DAY_RANGE_20261215 ── ── FLEET_DAY_ANALYTICS_20261215 ── (DEF-181)
    return layout("Trades", '<h1>Trades</h1>' + filt + head + table + note, user, "/trades", badge=badge)


def timeline_page(user, devs, rows, day, device, badge: int = 0, partial: bool = False, live: bool = False) -> str:
    labels = {d["key"]: d["label"] for d in devs}
    filt = (f'<form class="filters" data-auto method="get">{_device_select(devs, device)}'
            f'<label>Day<input type="date" name="day" value="{e(day)}"></label>{SHOW}</form>')
    trs = "".join(
        f'<tr><td>{hms(r["ts"])}</td><td class="muted">{hms(r["received_at"])}</td>'
        f'<td><b>{e(labels.get(r["device_key"], r["device_key"][:8]))}</b></td>'
        f'<td><span class="chip k-{e(r["kind"])}">{e(r["kind"].replace("_", " "))}</span></td>'
        f'<td>{e(strategies.say(r.get("summary")))}</td></tr>' for r in rows)   # ── UI_FLEET_20261225 ── code names
    table = (f'<div class="box"><div class="tbl stack"><table><tr><th>On machine</th><th>Received</th><th>Machine</th><th>Event</th>'
             f'<th>Detail</th></tr>{trs}</table></div></div>' if trs else '<div class="box"><p class="empty">No events on this day.</p></div>')
    return layout("Timeline", '<h1>Timeline</h1>' + filt + table, user, "/timeline", live=live, badge=badge, partial=partial)


def _oldline(text: str) -> str:   # ── UI_FLEET_20261225 ──
    return f'<p class="oldline">{re.sub(r"([+−]?₹[0-9,]+)", lambda x: f"<span class=nw>{x.group(1)}</span>", e(text))}</p>' if text else ""


def _day_reporting(n: int, sums, devs, old: Optional[Dict[str, float]]) -> tuple:
    """── UI_FLEET_20261225 ── (TD-358, finding 11) the "Machines reporting" figure ("5 of 6" when one of them went quiet
    today) and the line that names the quiet ones. old = {machine: the time its figures of today are from}."""
    labels = {d["key"]: d["label"] for d in devs}
    named = sorted((labels.get(k, k[:8]), ts, None) for k, ts in (old or {}).items() if any(s["device_key"] == k for s in sums))
    return f"{n - len(named)} of {n}" if named else str(n), includes_text(named)


# ── CHARGES_OPEN_LEGS_20261231 ── (TD-433) one line under a machine's figures, only while it has open legs
def _open_entry_line(o: Optional[Dict[str, Any]]) -> str:
    if not o or not o["legs"]:
        return ""
    return (f'<p class="meta">Entry charges on {o["legs"]} open leg{"" if o["legs"] == 1 else "s"}: '
            f'<b>{"—" if o["charges"] is None else money(-o["charges"])}</b> · not in Charges yet</p>')


OPEN_ENTRY_FOOT = (' Charges count a leg when it closes. Zerodha bills the entry on the day of the trade, so its own figure also has '
                   'the entry charges of the legs still open.')


def day_page(user, devs, sums, counts, day, badge: int = 0, partial: bool = False, live: bool = False,
             picked=(),   # ── FLEET_DAY_MACHINES_20261215 ── picked: the machines ticked (none = all)
             old: Optional[Dict[str, float]] = None, open_entry=None) -> str:   # ── UI_FLEET_20261225 ── ── CHARGES_OPEN_LEGS_20261231 ──
    """── FLEET_MTM_AND_SUMMARY_20261127 ── the app's Daily Summary: BOOKED (realised) P&L first, then charges and
    net after charges; open legs and their unrealised P&L shown apart, never as the day's result."""
    labels = {d["key"]: d["label"] for d in devs}
    filt = _day_filters(day, day, devs, picked)   # ── FLEET_DAY_RANGE_20261215 ── From / To  ── FLEET_DAY_MACHINES_20261215 ── machines
    cards, fleet_r, fleet_n = [], 0.0, 0.0
    for s in sorted(sums, key=lambda x: labels.get(x["device_key"], "")):
        t = s["totals"] or {}
        fleet_r += float(t.get("realised") or 0)
        fleet_n += booked_net(t) or 0.0
        c = counts.get(s["device_key"], {})
        rows = "".join(f'<tr><td><b>{e(r.get("codename") or r.get("id"))}</b></td><td class="r">{e(r.get("closed_trades"))}</td>'
                       f'<td class="r">{money(r.get("realised"))}</td><td class="r">{e(r.get("open_legs") or 0)}</td>'
                       f'<td class="r">{money(r.get("unrealised")) if r.get("open_legs") else "—"}</td></tr>'
                       for r in s["rows"] if r.get("state") != "IDLE")
        cards.append(
            f'<div class="card{" old" if (old or {}).get(s["device_key"]) else ""}"><h3>{e(labels.get(s["device_key"], s["device_key"][:8]))}</h3>'
            f'<div class="meta">last snapshot {hms(s["ts"])} IST · events streamed: '
            f'{c.get("TRADE_ENTRY", 0) + c.get("GROUP_ENTRY", 0)} entries, {c.get("TRADE_EXIT", 0) + c.get("GROUP_EXIT", 0)} exits, '
            f'{c.get("CRITICAL", 0) + c.get("ORDER_REJECTED", 0)} critical</div>'
            f'<div class="nums"><div><small>Booked (realised)</small>{money(t.get("realised"))}</div>'
            f'<div><small>Charges</small>{money(-float(t.get("charges") or 0))}</div>'
            f'<div><small>Net after charges</small>{money(booked_net(t))}</div>'
            f'<div><small>Closed trades</small>{e(t.get("closed_trades", "—"))}</div>'
            f'<div><small>Open legs</small>{e(t.get("open_legs", 0))}</div>'
            f'<div><small>Open P&amp;L (not booked)</small>{money(t.get("unrealised")) if t.get("open_legs") else "—"}</div></div>'
            + _open_entry_line((open_entry or {}).get(s["device_key"]))   # ── CHARGES_OPEN_LEGS_20261231 ──
            + (f'<div class="tbl"><table><tr><th>Strategy</th><th class="r">Closed</th><th class="r">Booked</th>'
               f'<th class="r">Open legs</th><th class="r">Open P&amp;L</th></tr>{rows}</table></div>' if rows else
               '<p class="muted">No live trades.</p>') + '</div>')
    reporting, includes = _day_reporting(len(sums), sums, devs, old)   # ── UI_FLEET_20261225 ──
    body = ('<h1>Day summary</h1>' + filt
            + f'<div class="kgrid">{_kpi("Fleet booked (LIVE)", money(fleet_r), "before charges")}{_kpi("After charges", money(fleet_n))}'
            f'{_kpi("Machines reporting", reporting)}</div>{_oldline(includes)}<div class="mt"></div>'
            + (f'<div class="cards">{"".join(cards)}</div>' if cards else '<div class="box"><p class="empty">No snapshot for this day.</p></div>')
            + '<p class="foot">Booked = realised P&amp;L of trades closed that day, before '
              'charges (the app\'s Daily Summary). Open legs are not counted in it.' + OPEN_ENTRY_FOOT + '</p>')
    return layout("Day summary", body, user, "/day", live=live, badge=badge, partial=partial)


# ── FLEET_DAY_RANGE_20261215 ── (TD-239) the Day summary for a period
def _day_filters(d_from: str, d_to: str, devs=(), picked=(), view: str = "") -> str:   # ── UI_FLEET_20261225 ── view: the open tab stays open
    """From / To, a tick box per machine (none ticked = all; several may be) and quick picks (today, this week
    from Wednesday, the day after the weekly expiry, this month, last 30 days) that keep the ticks. ── FLEET_DAY_MACHINES_20261215 ── (TD-240) machines"""
    from datetime import timedelta
    t = datetime.strptime(now_ist_day(), "%Y-%m-%d")
    picks = (("Today", t, t), ("This week", t - timedelta(days=(t.weekday() - 2) % 7), t),
             ("This month", t.replace(day=1), t), ("Last 30 days", t - timedelta(days=29), t))
    keep = [("device", k) for k in picked]
    links = "".join(f'<a href="/day?{urlencode([("from", a.strftime("%Y-%m-%d")), ("to", b.strftime("%Y-%m-%d"))] + keep)}">{n}</a>'
                    for n, a, b in picks)
    boxes = _device_ticks(devs, picked)   # ── FLEET_TRADES_MACHINES_20261215 ──
    tab = f'<input type="hidden" name="view" value="{e(view)}">' if view not in ("", "summary") else ""
    return (f'<form class="filters" data-auto method="get">{tab}<label>From<input type="date" name="from" value="{e(d_from)}"></label>'
            f'<label>To<input type="date" name="to" value="{e(d_to)}"></label>{boxes}'
            f'{SHOW}{links}</form>')


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except Exception:
        return 0.0


# ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) day_range_page's sums, moved out unchanged so the app's Day summary
# (app_fleet.day_range) adds up exactly the same: per machine {r booked, ch charges, n closed, days, ts, st {strategy:
# [closed, booked]}} and per day {r, ch, n, m machines}.
def range_numbers(sums) -> tuple:
    per_dev: Dict[str, Dict[str, Any]] = {}
    per_day: Dict[str, Dict[str, Any]] = {}
    for s in sums:
        t = s["totals"] or {}
        r_, ch, n = _f(t.get("realised")), _f(t.get("charges")), int(_f(t.get("closed_trades")))
        m = per_dev.setdefault(s["device_key"], {"r": 0.0, "ch": 0.0, "n": 0, "days": 0, "ts": 0.0, "st": {}})
        m["r"] += r_
        m["ch"] += ch
        m["n"] += n
        m["days"] += 1
        m["ts"] = max(m["ts"], _f(s.get("ts")))
        for row in s["rows"] or []:
            if not (_f(row.get("closed_trades")) or _f(row.get("realised"))):
                continue
            st = m["st"].setdefault(str(row.get("codename") or row.get("id")), [0, 0.0])
            st[0] += int(_f(row.get("closed_trades")))
            st[1] += _f(row.get("realised"))
        d = per_day.setdefault(s["day"], {"r": 0.0, "ch": 0.0, "n": 0, "m": 0})
        d["r"] += r_
        d["ch"] += ch
        d["n"] += n
        d["m"] += 1
    return per_dev, per_day


def day_range_page(user, devs, sums, counts, d_from, d_to, badge: int = 0, partial: bool = False,
                   live: bool = False, picked=(), legs=None,
                   view: str = "summary", an=None,   # ── FLEET_DAY_MACHINES_20261215 ── ── FLEET_DAY_ANALYTICS_20261215 ── legs, view
                   old: Optional[Dict[str, float]] = None,   # ── UI_FLEET_20261225 ── a period that ends today
                   open_entry=None) -> str:   # ── CHARGES_OPEN_LEGS_20261231 ── the legs open at the period's end
    # ── FLEET_LEDGER_20261215 ── an = (sums, legs, machines with a ledger) for the analytics tabs
    """Booked (realised) P&L, charges and closed trades added up over the days from d_from to d_to, from each
    machine's last snapshot of each day (the app's Daily Summary): fleet totals, a card per machine with its
    strategies, and one row per day. Open legs are a single day's matter: pick a day to see them."""
    labels = {d["key"]: d["label"] for d in devs}
    per_dev, per_day = range_numbers(sums)   # ── FLEET_APP_DAY_20261216 ── moved out unchanged, shared with the app
    fleet_r = sum(m["r"] for m in per_dev.values())
    fleet_ch = sum(m["ch"] for m in per_dev.values())
    cards = []
    for key, m in sorted(per_dev.items(), key=lambda kv: labels.get(kv[0], "")):
        c = counts.get(key, {})
        rows = "".join(f'<tr><td><b>{e(name)}</b></td><td class="r">{v[0]}</td><td class="r">{money(v[1])}</td></tr>'
                       for name, v in sorted(m["st"].items(), key=lambda kv: -kv[1][1]))
        cards.append(
            f'<div class="card"><h3>{e(labels.get(key, key[:8]))}</h3>'
            f'<div class="meta">{m["days"]} day(s) reported · last snapshot {dt(m["ts"])} IST · events streamed: '
            f'{c.get("TRADE_ENTRY", 0) + c.get("GROUP_ENTRY", 0)} entries, {c.get("TRADE_EXIT", 0) + c.get("GROUP_EXIT", 0)} exits, '
            f'{c.get("CRITICAL", 0) + c.get("ORDER_REJECTED", 0)} critical</div>'
            f'<div class="nums"><div><small>Booked (realised)</small>{money(m["r"])}</div>'
            f'<div><small>Charges</small>{money(-m["ch"])}</div>'
            f'<div><small>Net after charges</small>{money(m["r"] - m["ch"])}</div>'
            f'<div><small>Closed trades</small>{m["n"]}</div>'
            f'<div><small>Days reported</small>{m["days"]}</div>'
            f'<div><small>Net per day</small>{money((m["r"] - m["ch"]) / m["days"]) if m["days"] else "—"}</div></div>'
            + _open_entry_line((open_entry or {}).get(key))   # ── CHARGES_OPEN_LEGS_20261231 ──
            + (f'<div class="tbl"><table><tr><th>Strategy</th><th class="r">Closed</th><th class="r">Booked</th></tr>'
               f'{rows}</table></div>' if rows else '<p class="muted">No live trades.</p>') + '</div>')
    day_rows = "".join(
        f'<tr><td><a href="/day?day={e(k)}">{e(k)}</a></td><td class="r">{d["m"]}</td><td class="r">{d["n"]}</td>'
        f'<td class="r">{money(d["r"])}</td><td class="r">{money(-d["ch"])}</td><td class="r">{money(d["r"] - d["ch"])}</td></tr>'
        for k, d in sorted(per_day.items(), reverse=True))
    by_day = (f'<div class="box mt"><h4>BY DAY <span class="muted">newest first · open a day for its open legs</span></h4>'
              f'<div class="tbl"><table><tr><th>Day</th><th class="r">Machines</th><th class="r">Closed</th>'
              f'<th class="r">Booked</th><th class="r">Charges</th><th class="r">Net after charges</th></tr>{day_rows}'
              f'<tr><td><b>Total</b></td><td></td><td class="r"><b>{sum(d["n"] for d in per_day.values())}</b></td>'
              f'<td class="r">{money(fleet_r)}</td><td class="r">{money(-fleet_ch)}</td>'
              f'<td class="r">{money(fleet_r - fleet_ch)}</td></tr></table></div></div>' if day_rows else "")
    view = day_analytics.view_of(view)
    top = ('<h1>Day summary</h1>' + _day_filters(d_from, d_to, devs, picked, view)   # ── FLEET_DAY_MACHINES_20261215 ──
           + f'<p class="muted">{e(d_from)} to {e(d_to)} · {len(per_day)} day(s) with a summary</p>'
           + day_analytics.subtabs(view, d_from, d_to, picked))   # ── FLEET_DAY_ANALYTICS_20261215 ── (TD-242) the analytics tabs
    if view != "summary":
        a_s, a_l, cov = an if an else (sums, legs or [], set())   # ── FLEET_LEDGER_20261215 ──
        keys = list(picked) or [d["key"] for d in devs]
        return layout("Day summary", top + day_analytics.render(
            view, a_s, a_l, d_from, d_to, ledger_names=[labels.get(k, k) for k in keys if k in cov],
            other_names=[labels.get(k, k) for k in keys if k not in cov]), user, "/day",
            live=live, badge=badge, partial=partial)
    body = (top
            + f'<div class="kgrid">{_kpi("Fleet booked (LIVE)", money(fleet_r), "before charges")}'
            f'{_kpi("After charges", money(fleet_r - fleet_ch))}{_kpi("Machines reporting", str(len(per_dev)))}</div>'
            f'{_oldline(_day_reporting(0, sums, devs, old)[1])}<div class="mt"></div>'   # ── UI_FLEET_20261225 ──
            + (f'<div class="cards">{"".join(cards)}</div>' if cards else
               '<div class="box"><p class="empty">No snapshot in this period.</p></div>')
            + by_day
            + '<p class="foot">Booked = realised P&amp;L of trades closed in the period, before charges: each day\'s '
              'Daily Summary (the machine\'s last snapshot of that day) added up. Open legs are not counted; open a '
              'single day to see them.' + OPEN_ENTRY_FOOT + '</p>')
    return layout("Day summary", body, user, "/day", live=live, badge=badge, partial=partial)


# ── LOG_AGENT_20261215 ── (TD-235) the nightly health reports written by the scheduled Claude task
def health_page(user, reports, badge: int = 0) -> str:
    if not reports:
        body = ('<div class="box"><p class="empty">No health report yet. Each evening after the close a scheduled '
                'Claude task reads every machine\'s alerts and day log and writes one here.</p></div>')
    else:
        body = ""
        for r in reports:
            att = [m for m in r["machines"] if m["status"] == "attention"]
            rows = "".join(
                f'<tr><td><b>{e(m["label"])}</b></td><td><span class="chip k-{"CRITICAL" if m["status"] == "attention" else "TRADE_EXIT"}">'
                f'{"attention" if m["status"] == "attention" else "ok"}</span></td><td>{e(m["text"])}</td></tr>'
                for m in sorted(r["machines"], key=lambda m: (m["status"] != "attention", m["label"])))
            body += (f'<div class="box"><h4>{e(r["day"])} · {len(r["machines"]) - len(att)} ok, {len(att)} need attention'
                     f' <span class="muted">· by {e(r["author"])} at {e(dt(r["created"]))}</span></h4>'
                     f'<p>{e(r["summary"])}</p>'
                     + (f'<div class="tbl stack"><table><tr><th>Machine</th><th>Status</th><th>What happened · cause · fix</th></tr>'
                        f'{rows}</table></div>' if rows else "") + '</div>')
    note = ('<p class="foot">Written by a scheduled Claude task from each machine\'s alerts and day log. It never changes '
            'a machine: a fix is applied by an admin through the machine\'s Support page.</p>')
    return layout("Health", '<h1>Health</h1>' + body + note, user, "/health", badge=badge)


# ── STOCK_SCREENER_20261231 ── (TD-434) what screener.view() found, and the words both the website and the app put to it
SCREENER_FOOT = ("Prices are NSE's free feed, 1 to 3 minutes behind, read every 3 minutes from 09:15 to the close. Funds (ETFs) are listed "
                 "but not sent to Telegram. For information only, not advice to buy or sell.")


def _pc(v: Any, nd: int = 1) -> str:
    return "—" if v is None else f"{'+' if v > 0 else '−' if v < 0 else ''}{abs(v):.{nd}f}%"


def screener_head(d: Dict[str, Any]) -> str:
    if d["day"] != d["today"]:
        return f"{screener.day_words(d['day'])}, as it stood at the end of that day"
    if not d["scan"] or now_ist_day(d["scan"]) != d["today"]:
        return "No scan yet today. It runs on trading days from 09:15 to the close."
    return f"Last scan {hm(d['scan'])} IST · {d['stocks']:,} stocks"


def screener_page(user, d: Dict[str, Any], badge: int = 0, partial: bool = False) -> str:
    live = d["day"] == d["today"]
    opts = "".join(f'<option value="{e(x)}"{" selected" if x == d["day"] else ""}>{"Today" if x == d["today"] else e(screener.day_words(x))}'
                   f'</option>' for x in d["days"])
    body = ('<div class="mhead"><div><h1>Stock screener</h1>' + f'<div class="meta">{e(screener_head(d))}</div></div></div>'
            f'<form class="filters" data-auto method="get"><label>Day<select name="day">{opts}</select></label>'
            f'<label>20 EMA crossover<select name="any"><option value="">In the last finished hour</option>'
            f'<option value="1"{" selected" if d["wide"] else ""}>Any time today</option></select></label>{SHOW}</form>'
            + (f'<div class="scr-n">{"".join(f"<p>{e(n)}</p>" for n in d["notes"])}</div>' if d["notes"] else ""))
    for s in d["screens"]:
        high = s["id"] == "HIGH"
        trs = []
        for r in s["rows"]:
            last = (f'{e(screener.price(r["top"]))}<small>{e(screener.day_words(r["top_day"])) if r["whole"] else "last 15 months only"}</small>'
                    if high else f'{r["adx"]:.0f}')
            trs.append(f'<tr{"" if r["on_now"] else " class=off"}><td class="c"><b><a href="{e(r["chart"])}" target="_blank" rel="noopener noreferrer">'
                       f'{e(r["symbol"])}</a></b>{" <span class=chip>fund</span>" if r["fund"] else ""}<small>{e(r["name"])}</small></td>'
                       f'<td data-l="at">{hm(r["ts"])}</td><td class="r" data-l="price then">{e(screener.price(r["px"]))}</td>'
                       f'<td class="r pl">{e(screener.price(r["last"]))}<small>{_pc(r["pct"])} {"today" if live else "that day"}</small></td>'
                       f'<td class="r" data-l="since the match">{_pc(r["since"])}</td>'
                       f'<td class="r" data-l="volume">{r["volx"]:.1f}×</td><td class="r" data-l="RSI">{r["rsi"]:.0f}</td>'
                       f'<td class="r" data-l="{"old high" if high else "ADX"}">{last}</td>'
                       f'<td data-l="matches">{"yes" if r["on_now"] else "no longer"}</td></tr>')
        n = len(s["rows"])
        table = (f'<div class="tbl legs"><table><tr><th>Stock</th><th>Matched</th><th class="r">Price then</th>'
                 f'<th class="r">{"Last price" if live else "Close"}</th><th class="r">Since the match</th><th class="r">Volume</th><th class="r">RSI</th>'
                 f'<th class="r">{"Old high" if high else "ADX"}</th><th>Matches {"now" if live else "at the end"}</th></tr>{"".join(trs)}</table></div>' if trs
                 else f'<p class="empty">No stock has matched {"so far today" if live else "on this day"}.</p>')
        body += (f'<div class="box scr" data-screen="{e(s["id"])}"><h4>{e(s["name"])} <span class="muted">{n} stock{"" if n == 1 else "s"}</span></h4>'
                 f'<p>{e(s["rule"])}</p>{table}</div>')
    return layout("Stock screener", body + f'<p class="foot">{e(SCREENER_FOOT)}</p>', user, "/screener", live=live, badge=badge, partial=partial)


def now_ist_day(now: Optional[float] = None) -> str:
    return datetime.fromtimestamp(time.time() if now is None else now, IST).strftime("%Y-%m-%d")


# ── PORTAL_USERS_ADMIN_20261127 ── (TD-113) one-time setup link page
def setup_page(inv: Dict[str, Any], qr: Optional[str], uri: str, error: str = "") -> str:
    err = f'<p class="err">{e(error)}</p>' if error else ""
    what = "Set up your sign-in" if inv["mode"] == "new" else "Reset your sign-in"
    qr_html = (f'<div class="qr">{qr}</div>' if qr else "")
    body = (f'<form class="login" method="post"><div class="brand"><i></i>SCALP FLEET MONITOR</div><h2>{what}</h2>'
            f'<p class="muted small">Fleet Monitor account <b>{e(inv["username"])}</b>'
            f' ({e(inv["role"])})</p>{err}'
            '<label>1. Choose a password (10+ characters)</label>'
            '<input name="password" type="password" autocomplete="new-password" minlength="10" required>'
            '<label>Same password again</label>'
            '<input name="password2" type="password" autocomplete="new-password" minlength="10" required>'
            '<label>2. Add this account to an authenticator app</label>'
            '<ol><li>Open Google Authenticator, Microsoft Authenticator or 1Password.</li>'
            '<li>Add an account and scan this code, or type the setup key.</li></ol>'
            f'<p class="small"><a href="{e(uri)}">On this phone? Tap to add it to your authenticator app</a></p>'
            '<p class="muted small">On iPhone this opens <b>Passwords</b>: tap '
            '<b>+</b> to save a new entry (website 139-59-8-202.sslip.io, your username and this password), '
            'then come back here and type the 6-digit code it shows.</p>'   # ── PORTAL_COPY_FIX_20261127 ──
            f'{qr_html}<div class="setupkey">{e(inv["totp_secret"])}</div>'
            '<label>3. Enter the 6-digit code the app shows now</label>'
            '<input name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9 ]{6,7}" required>'
            f'<button class="p">Finish and sign in</button>'
            f'<p class="muted small">This link works once. Keep your phone: the app '
            f'asks for a code at every sign-in.</p></form>')
    return layout(what, body, None)


def setup_gone_page() -> str:
    return layout("Link expired", '<div class="login"><div class="brand"><i></i>SCALP FLEET MONITOR</div>'
                  '<h2>This link no longer works</h2>'
                  '<p>It has expired, was already used, or was replaced by a newer one. '
                  'Ask Anbu for a new link.</p><p><a href="/login">Go to sign-in</a></p></div>', None)
