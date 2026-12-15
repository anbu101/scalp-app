#!/usr/bin/env python3
"""FLEET_DAY_ANALYTICS_20261215 — Fleet Monitor Day summary analytics (TD-242) and Trades in the order entered (DEF-181).

TD-242: for a period (and the ticked machines) the Day summary gets tabs like the app's backtest result:
Summary · Advanced KPIs · Equity curve · Strategies · Exit reasons · Time of day · Weekly · Monthly.
By day = each machine's Daily Summary (net = booked − charges); by trade = the trade legs closed in the period,
legs of one strategy entered in the same second = one trade. New module monitor_server/day_analytics.py.
DEF-181: Trades were newest entry first (DEF-180's fix); Anbu wants the order entered: oldest first now, a trade's
legs together with its open legs last; the CSV the same. The newest 2000 legs are still the ones read.
Tests monitor_server/test_monitor_server.py (TC-MONSRV-0137..0138; 0134 and 0136 reworded). Fleet Monitor only.
Usage: python3 apply_fleet_day_analytics.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'FLEET_DAY_ANALYTICS_20261215'
PARENT = 'FLEET_TRADES_MACHINES_20261215'
PARENT_FILE = 'monitor_server/pages.py'
TESTS = [
 [
  ".",
  [
   "python3",
   "monitor_server/test_monitor_server.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "monitor_server/pages.py": [
  [
   "import tg_commands      # ── TG_CHANNEL_20261215 ──\n",
   "import tg_commands      # ── TG_CHANNEL_20261215 ──\nimport day_analytics    # ── FLEET_DAY_ANALYTICS_20261215 ──\n",
   1
  ],
  [
   "CSS_VER = _ver(CSS)\n",
   "CSS += \".eqc{width:100%;height:auto;display:block}\"   # ── FLEET_DAY_ANALYTICS_20261215 ── the Day summary equity curve\nCSS_VER = _ver(CSS)\n",
   1
  ],
  [
   "                   live: bool = False, picked=()) -> str:   # ── FLEET_DAY_MACHINES_20261215 ──\n",
   "                   live: bool = False, picked=(), legs=None,\n                   view: str = \"summary\") -> str:   # ── FLEET_DAY_MACHINES_20261215 ── ── FLEET_DAY_ANALYTICS_20261215 ── legs, view\n",
   1
  ],
  [
   "    body = ('<h1>Day summary</h1>' + _day_filters(d_from, d_to, devs, picked)   # ── FLEET_DAY_MACHINES_20261215 ──\n            + f'<p class=\"muted\">{e(d_from)} to {e(d_to)} · {len(per_day)} day(s) with a summary</p>'\n",
   "    view = day_analytics.view_of(view)\n    top = ('<h1>Day summary</h1>' + _day_filters(d_from, d_to, devs, picked)   # ── FLEET_DAY_MACHINES_20261215 ──\n           + f'<p class=\"muted\">{e(d_from)} to {e(d_to)} · {len(per_day)} day(s) with a summary</p>'\n           + day_analytics.subtabs(view, d_from, d_to, picked))   # ── FLEET_DAY_ANALYTICS_20261215 ── (TD-242) the analytics tabs\n    if view != \"summary\":\n        return layout(\"Day summary\", top + day_analytics.render(view, sums, legs or [], d_from, d_to), user, \"/day\",\n                      live=live, badge=badge, partial=partial)\n    body = (top\n",
   1
  ],
  [
   "            'net is after charges where the machine has them. Newest entry first.</p>')   # ── FLEET_DAY_RANGE_20261215 ──\n",
   "            'net is after charges where the machine has them. In the order entered, oldest first.</p>')   # ── FLEET_DAY_RANGE_20261215 ── ── FLEET_DAY_ANALYTICS_20261215 ── (DEF-181)\n",
   1
  ]
 ],
 "monitor_server/server.py": [
  [
   "    if d_from != d_to:\n        return pages.day_range_page(u, devs, only(store.day_summaries_between(d_from, d_to)),\n                                    only_c(store.event_counts(d_from, d_to)), d_from, d_to, badge=_badge(),\n                                    partial=_partial(request), live=d_to == today, picked=pick)\n",
   "    if d_from != d_to:\n        # ── FLEET_DAY_ANALYTICS_20261215 ── (TD-242) ?view= an analytics tab; the trade legs are read only for those tabs\n        view = q.get(\"view\", \"summary\")[:20]\n        legs = store.legs(d_from, d_to, pick, None, limit=50000) if view not in (\"\", \"summary\") else None\n        return pages.day_range_page(u, devs, only(store.day_summaries_between(d_from, d_to)),\n                                    only_c(store.event_counts(d_from, d_to)), d_from, d_to, badge=_badge(),\n                                    partial=_partial(request), live=d_to == today, picked=pick, legs=legs, view=view)\n",
   1
  ]
 ],
 "monitor_server/store.py": [
  [
   "        out.append(r)\n    return out\n\n\ndef open_legs(",
   "        out.append(r)\n    out.reverse()   # ── FLEET_DAY_ANALYTICS_20261215 ── (DEF-181) in the order entered, oldest first: SQL picks the newest `limit`\n    return out\n\n\ndef open_legs(",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "check(\"TC-MONSRV-0134 Trades are listed newest entry first (the In column), a trade's legs together with its open \"\n      \"legs first; a leg carried from the day before comes last; the page and the CSV follow the same order\",\n      od == [\"B2\", \"B1\", \"C1\", \"A1\", \"D1\"]\n      and tp.find(\">B2<\") < tp.find(\">B1<\") < tp.find(\">C1<\") < tp.find(\">A1<\") < tp.find(\">D1<\") and tp.find(\">B2<\") > 0\n      and \"Newest entry first\" in tp, (od, tp[-1500:]))\n",
   "check(\"TC-MONSRV-0134 Trades are listed in the order entered, oldest first (the In column; FLEET_DAY_ANALYTICS_20261215, DEF-181), \"\n      \"a trade's legs together with its open legs last; a leg carried from the day before comes first; the page \"\n      \"and the CSV follow the same order\",\n      od == [\"D1\", \"A1\", \"C1\", \"B1\", \"B2\"]\n      and tp.find(\">D1<\") < tp.find(\">A1<\") < tp.find(\">C1<\") < tp.find(\">B1<\") < tp.find(\">B2<\") and tp.find(\">D1<\") > 0\n      and \"In the order entered, oldest first\" in tp, (od, tp[-1500:]))\n",
   1
  ],
  [
   "      and t2.find(\">Z9<\") < t2.find(\">B2<\") and t2.find(\">Z9<\") > 0 and \">D1<\" in t2\n",
   "      and t2.find(\">B2<\") < t2.find(\">Z9<\") and t2.find(\">B2<\") > 0 and \">D1<\" in t2   # FLEET_DAY_ANALYTICS_20261215: oldest first\n",
   1
  ],
  [
   "\n\nuv.should_exit = True\n",
   "\n\n# ── FLEET_DAY_ANALYTICS_20261215 ── (TD-242) Day summary analytics tabs for a period + machines; (DEF-181) Trades oldest entry first\nimport day_analytics as _da   # noqa: E402\nfrom datetime import datetime as _dtm   # noqa: E402\n\n\ndef _ist(s):\n    return int(_dtm.strptime(s, \"%Y-%m-%d %H:%M\").replace(tzinfo=store.IST).timestamp())\n\n\nwith store.conn() as c:\n    for lid, day, ets, xts, net, why in [(\"A1\", \"2026-10-05\", \"2026-10-05 10:00\", \"2026-10-05 10:30\", 500, \"TP\"),\n                                         (\"A2\", \"2026-10-05\", \"2026-10-05 10:00\", \"2026-10-05 11:00\", -100, \"SL\"),\n                                         (\"A3\", \"2026-10-06\", \"2026-10-06 14:00\", \"2026-10-06 14:20\", -300, \"SL\")]:\n        d = {\"id\": lid, \"symbol\": \"S\" + lid, \"entry_ts\": _ist(ets), \"exit_ts\": _ist(xts), \"net\": net, \"reason\": why}\n        c.execute(\"INSERT OR REPLACE INTO legs (device_key, leg_id, strategy_id, day, entry_ts, exit_ts, is_open, data,\"\n                  \" updated_at) VALUES ('RGA', ?, 'IC_V4', ?, ?, ?, 0, ?, ?)\",\n                  (lid, day, d[\"entry_ts\"], d[\"exit_ts\"], _json.dumps(d), time.time()))\nP137 = \"/day?from=2026-10-05&to=2026-10-08&device=RGA&view=\"\nv = {k: admin.get(P137 + k).text for k in (\"kpis\", \"equity\", \"strategies\", \"exits\", \"time\", \"weekly\", \"monthly\", \"bogus\")}\nall_k = admin.get(\"/day?from=2026-10-05&to=2026-10-08&view=kpis\").text\nsumm = admin.get(\"/day?from=2026-10-05&to=2026-10-08&device=RGA\").text\ncheck(\"TC-MONSRV-0137 Day summary analytics tabs for a period and the ticked machines: Advanced KPIs by day (net after \"\n      \"charges, win days, best / worst day, profit factor, max drawdown with its days, return ÷ max DD) and by trade \"\n      \"(legs entered together = one trade: trades, win rate, expectancy, win/loss size, largest win / loss, holds); \"\n      \"equity curve + drawdown chart; strategies; exit reasons; time of day + weekday; weekly; monthly; the tabs keep \"\n      \"the filters; an unknown tab is the Summary; no machine ticked = all machines\",\n      \"+₹730\" in v[\"kpis\"] and \"66.7%\" in v[\"kpis\"] and \"+₹900\" in v[\"kpis\"] and \"−₹450\" in v[\"kpis\"]\n      and \"2026-10-05 → 2026-10-06\" in v[\"kpis\"] and \"2.62\" in v[\"kpis\"] and \"1.62\" in v[\"kpis\"]\n      and \"50.0%\" in v[\"kpis\"] and \"+₹50\" in v[\"kpis\"] and \"+₹400\" in v[\"kpis\"] and \"−₹300\" in v[\"kpis\"]\n      and \"1.33\" in v[\"kpis\"] and \"40m\" in v[\"kpis\"] and \"BY TRADE\" in v[\"kpis\"]\n      and '<svg class=\"eqc\"' in v[\"equity\"] and \"End: <span class=\\\"pos\\\">+₹730</span>\" in v[\"equity\"]\n      and \"DRAWDOWN\" in v[\"equity\"]\n      and \"<b>Icefield</b></td><td class=\\\"r\\\">3</td><td class=\\\"r\\\"><span class=\\\"pos\\\">+₹600</span>\" in v[\"strategies\"]\n      and \"<b>Velvet</b>\" in v[\"strategies\"] and \"+₹100\" in v[\"strategies\"]\n      and \"<b>TP</b></td><td class=\\\"r\\\">1</td>\" in v[\"exits\"] and \"<b>SL</b></td><td class=\\\"r\\\">2</td>\" in v[\"exits\"]\n      and \"−₹400\" in v[\"exits\"]\n      and \"10:00–10:59\" in v[\"time\"] and \"14:00–14:59\" in v[\"time\"] and \"<b>Mon</b>\" in v[\"time\"] and \"<b>Tue</b>\" in v[\"time\"]\n      and \"Week of 05 Oct 2026\" in v[\"weekly\"] and \"+₹730\" in v[\"weekly\"] and \"<b>Oct 2026</b>\" in v[\"monthly\"]\n      and \"BY DAY\" in v[\"bogus\"] and 'class=on>Summary<' in v[\"bogus\"]\n      and \"view=kpis&device=RGA\" in summ and \"BY DAY\" in summ and \"+₹2,530\" in all_k,\n      ({k: x[-600:] for k, x in v.items() if k in (\"kpis\", \"strategies\")}))\ncheck(\"TC-MONSRV-0138 analytics with no Daily Summary and no trade in the period say so instead of empty tiles\",\n      \"No snapshot or trade in this period\" in admin.get(\"/day?from=2026-09-01&to=2026-09-03&view=kpis\").text\n      and _da.view_of(\"x\") == \"summary\" and _da.periods([], \"weekly\") == [])\n\n\nuv.should_exit = True\n",
   1
  ],
  [
   "#                                        ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) TC-MONSRV-0136\n",
   "#                                        ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) TC-MONSRV-0136\n#                                        ── FLEET_DAY_ANALYTICS_20261215 ── (TD-242, DEF-181) TC-MONSRV-0137…0138, 0134/0136 reworded\n",
   1
  ]
 ]
}

NEW_FILES = {
 "monitor_server/day_analytics.py": "\"\"\"── FLEET_DAY_ANALYTICS_20261215 ── (TD-242) Day summary analytics for a period, like the app's backtest result tabs.\n\nTwo sources, each named on the page:\n  by day    each machine's Daily Summary (its last snapshot of the day): booked (realised) P&L, charges, closed\n            trades, per strategy. Net = booked − charges, as on the Summary tab.\n  by trade  the machines' trade legs closed in the period (net after charges where the machine has them). Legs of\n            one strategy on one machine entered in the same second are one trade.\nTabs: Advanced KPIs · Equity curve · Strategies · Exit reasons · Time of day · Weekly · Monthly.\nPure functions; pages.py draws the page around them. SVG uses presentation attributes only (the CSP allows no\ninline style).\n\"\"\"\nfrom __future__ import annotations\n\nfrom datetime import datetime, timedelta\nfrom statistics import median\nfrom typing import Any, Dict, Iterable, List, Optional\nfrom urllib.parse import urlencode\n\nfrom store import IST\n\nVIEWS = [(\"summary\", \"Summary\"), (\"kpis\", \"Advanced KPIs\"), (\"equity\", \"Equity curve\"), (\"strategies\", \"Strategies\"),\n         (\"exits\", \"Exit reasons\"), (\"time\", \"Time of day\"), (\"weekly\", \"Weekly\"), (\"monthly\", \"Monthly\")]\nVIEW_KEYS = {k for k, _ in VIEWS}\nWEEKDAYS = [\"Mon\", \"Tue\", \"Wed\", \"Thu\", \"Fri\", \"Sat\", \"Sun\"]\n\n\ndef view_of(v: Any) -> str:\n    return v if v in VIEW_KEYS else \"summary\"\n\n\ndef _f(v: Any) -> float:\n    try:\n        return float(v or 0)\n    except Exception:\n        return 0.0\n\n\n# ── the numbers ────────────────────────────────────────────────────────\ndef daily(sums: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:\n    \"\"\"One row per day, oldest first, the machines added up.\"\"\"\n    by: Dict[str, Dict[str, Any]] = {}\n    for s in sums:\n        t = s.get(\"totals\") or {}\n        d = by.setdefault(s[\"day\"], {\"day\": s[\"day\"], \"booked\": 0.0, \"charges\": 0.0, \"closed\": 0, \"machines\": 0})\n        d[\"booked\"] += _f(t.get(\"realised\"))\n        d[\"charges\"] += _f(t.get(\"charges\"))\n        d[\"closed\"] += int(_f(t.get(\"closed_trades\")))\n        d[\"machines\"] += 1\n    out = sorted(by.values(), key=lambda d: d[\"day\"])\n    for d in out:\n        d[\"net\"] = d[\"booked\"] - d[\"charges\"]\n    return out\n\n\ndef trades(legs: Iterable[Dict[str, Any]], d_from: str, d_to: str) -> List[Dict[str, Any]]:\n    \"\"\"Closed legs whose exit day is in the period, grouped into trades, oldest entry first.\"\"\"\n    by: Dict[tuple, Dict[str, Any]] = {}\n    for r in legs:\n        x = r.get(\"data\") or {}\n        if x.get(\"open\") or r.get(\"is_open\") or not (d_from <= str(r.get(\"day\") or \"\") <= d_to):\n            continue\n        ets, xts = int(_f(x.get(\"entry_ts\"))), int(_f(x.get(\"exit_ts\")))\n        t = by.setdefault((r[\"device_key\"], r.get(\"strategy_id\") or \"\", ets),\n                          {\"device\": r[\"device_key\"], \"strategy\": r.get(\"strategy_id\") or \"\", \"entry_ts\": ets,\n                           \"exit_ts\": xts, \"net\": 0.0, \"legs\": 0, \"reason\": \"\"})\n        t[\"net\"] += _f(x.get(\"net\"))\n        t[\"legs\"] += 1\n        if xts >= t[\"exit_ts\"]:\n            t[\"exit_ts\"], t[\"reason\"] = xts, str(x.get(\"reason\") or \"\")\n    return sorted(by.values(), key=lambda t: t[\"entry_ts\"])\n\n\ndef closed_legs(legs: Iterable[Dict[str, Any]], d_from: str, d_to: str) -> List[Dict[str, Any]]:\n    return [r[\"data\"] for r in legs if not (r.get(\"data\") or {}).get(\"open\") and not r.get(\"is_open\")\n            and d_from <= str(r.get(\"day\") or \"\") <= d_to]\n\n\ndef _streaks(vals: List[float]) -> tuple:\n    best = worst = run_w = run_l = 0\n    for v in vals:\n        run_w, run_l = (run_w + 1, 0) if v > 0 else (0, run_l + 1) if v < 0 else (0, 0)\n        best, worst = max(best, run_w), max(worst, run_l)\n    return best, worst\n\n\ndef drawdown(days: List[Dict[str, Any]]) -> Dict[str, Any]:\n    \"\"\"Largest fall of the running net from a high, with the high's and the low's day.\"\"\"\n    eq = peak = 0.0\n    peak_day = None\n    out = {\"dd\": 0.0, \"peak_day\": None, \"low_day\": None}\n    for d in days:\n        eq += d[\"net\"]\n        if eq > peak:\n            peak, peak_day = eq, d[\"day\"]\n        if peak - eq > out[\"dd\"]:\n            out = {\"dd\": peak - eq, \"peak_day\": peak_day, \"low_day\": d[\"day\"]}\n    return out\n\n\ndef kpis(days: List[Dict[str, Any]], trs: List[Dict[str, Any]]) -> Dict[str, Any]:\n    traded = [d for d in days if d[\"closed\"] or round(d[\"net\"])]\n    nets = [d[\"net\"] for d in traded]\n    win = [v for v in nets if v > 0]\n    loss = [v for v in nets if v < 0]\n    total = sum(d[\"net\"] for d in days)\n    dd = drawdown(days)\n    ws, ls = _streaks(nets)\n    k: Dict[str, Any] = {\n        \"net\": total, \"booked\": sum(d[\"booked\"] for d in days), \"charges\": sum(d[\"charges\"] for d in days),\n        \"days\": len(traded), \"win_days\": len(win), \"loss_days\": len(loss),\n        \"win_day_pct\": (len(win) / len(traded) * 100) if traded else None,\n        \"avg_day\": (total / len(traded)) if traded else None,\n        \"avg_win_day\": (sum(win) / len(win)) if win else None, \"avg_loss_day\": (sum(loss) / len(loss)) if loss else None,\n        \"best\": max(traded, key=lambda d: d[\"net\"]) if traded else None,\n        \"worst\": min(traded, key=lambda d: d[\"net\"]) if traded else None,\n        \"pf_days\": (sum(win) / -sum(loss)) if loss else None,\n        \"dd\": dd, \"ret_dd\": (total / dd[\"dd\"]) if dd[\"dd\"] else None, \"win_streak\": ws, \"loss_streak\": ls,\n    }\n    tn = [t[\"net\"] for t in trs]\n    tw = [t for t in trs if t[\"net\"] > 0]\n    tl = [t for t in trs if t[\"net\"] < 0]\n    hold = [t[\"exit_ts\"] - t[\"entry_ts\"] for t in trs if t[\"exit_ts\"] and t[\"entry_ts\"]]\n    hw = [t[\"exit_ts\"] - t[\"entry_ts\"] for t in tw if t[\"exit_ts\"] and t[\"entry_ts\"]]\n    hl = [t[\"exit_ts\"] - t[\"entry_ts\"] for t in tl if t[\"exit_ts\"] and t[\"entry_ts\"]]\n    tws, tls = _streaks(tn)\n    k.update({\n        \"trades\": len(trs), \"t_net\": sum(tn), \"t_win_pct\": (len(tw) / len(trs) * 100) if trs else None,\n        \"expectancy\": (sum(tn) / len(trs)) if trs else None,\n        \"pf_trades\": (sum(t[\"net\"] for t in tw) / -sum(t[\"net\"] for t in tl)) if tl else None,\n        \"avg_win\": (sum(t[\"net\"] for t in tw) / len(tw)) if tw else None,\n        \"avg_loss\": (sum(t[\"net\"] for t in tl) / len(tl)) if tl else None,\n        \"largest_win\": max(tn) if tw else None, \"largest_loss\": min(tn) if tl else None,\n        \"t_win_streak\": tws, \"t_loss_streak\": tls,\n        \"avg_hold\": (sum(hold) / len(hold)) if hold else None, \"median_hold\": median(hold) if hold else None,\n        \"avg_hold_win\": (sum(hw) / len(hw)) if hw else None, \"avg_hold_loss\": (sum(hl) / len(hl)) if hl else None,\n    })\n    k[\"win_loss_size\"] = (k[\"avg_win\"] / -k[\"avg_loss\"]) if k[\"avg_win\"] and k[\"avg_loss\"] else None\n    return k\n\n\ndef periods(days: List[Dict[str, Any]], how: str) -> List[Dict[str, Any]]:\n    \"\"\"Weekly (weeks from Monday) or monthly rows, newest first, with the running net.\"\"\"\n    by: Dict[str, Dict[str, Any]] = {}\n    for d in days:\n        dt = datetime.strptime(d[\"day\"], \"%Y-%m-%d\")\n        if how == \"weekly\":\n            start = dt - timedelta(days=dt.weekday())\n            key, label = start.strftime(\"%Y-%m-%d\"), \"Week of \" + start.strftime(\"%d %b %Y\")\n        else:\n            key, label = dt.strftime(\"%Y-%m\"), dt.strftime(\"%b %Y\")\n        p = by.setdefault(key, {\"key\": key, \"label\": label, \"days\": 0, \"closed\": 0, \"booked\": 0.0, \"charges\": 0.0,\n                                \"net\": 0.0, \"win_days\": 0, \"loss_days\": 0})\n        if d[\"closed\"] or round(d[\"net\"]):\n            p[\"days\"] += 1\n            if d[\"net\"] > 0:\n                p[\"win_days\"] += 1\n            elif d[\"net\"] < 0:\n                p[\"loss_days\"] += 1\n        p[\"closed\"] += d[\"closed\"]\n        p[\"booked\"] += d[\"booked\"]\n        p[\"charges\"] += d[\"charges\"]\n        p[\"net\"] += d[\"net\"]\n    out = sorted(by.values(), key=lambda p: p[\"key\"])\n    run = 0.0\n    for p in out:\n        run += p[\"net\"]\n        p[\"cum\"] = run\n    return list(reversed(out))\n\n\ndef strategies(sums: Iterable[Dict[str, Any]], trs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:\n    \"\"\"Per strategy: from the Daily Summary (closed trades, booked, its own good and bad days, before charges) and\n    from the trade legs (trades, win %, net after charges).\"\"\"\n    by: Dict[str, Dict[str, Any]] = {}\n    perday: Dict[tuple, float] = {}\n    for s in sums:\n        for row in s.get(\"rows\") or []:\n            if not (_f(row.get(\"closed_trades\")) or _f(row.get(\"realised\"))):\n                continue\n            sid = str(row.get(\"id\") or row.get(\"codename\") or \"?\")\n            st = by.setdefault(sid, {\"id\": sid, \"name\": str(row.get(\"codename\") or sid), \"closed\": 0, \"booked\": 0.0,\n                                     \"trades\": 0, \"wins\": 0, \"t_net\": 0.0})\n            st[\"closed\"] += int(_f(row.get(\"closed_trades\")))\n            st[\"booked\"] += _f(row.get(\"realised\"))\n            perday[(sid, s[\"day\"])] = perday.get((sid, s[\"day\"]), 0.0) + _f(row.get(\"realised\"))\n    for t in trs:\n        st = by.setdefault(t[\"strategy\"], {\"id\": t[\"strategy\"], \"name\": t[\"strategy\"], \"closed\": 0, \"booked\": 0.0,\n                                           \"trades\": 0, \"wins\": 0, \"t_net\": 0.0})\n        st[\"trades\"] += 1\n        st[\"wins\"] += t[\"net\"] > 0\n        st[\"t_net\"] += t[\"net\"]\n    for sid, st in by.items():\n        vals = [v for (k, _), v in perday.items() if k == sid]\n        st[\"days\"] = len(vals)\n        st[\"win_days\"] = sum(v > 0 for v in vals)\n        st[\"best\"] = max(vals) if vals else None\n        st[\"worst\"] = min(vals) if vals else None\n    return sorted(by.values(), key=lambda s: -s[\"booked\"])\n\n\ndef exit_reasons(legs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:\n    by: Dict[str, Dict[str, Any]] = {}\n    for x in legs:\n        r = by.setdefault(str(x.get(\"reason\") or \"—\"), {\"reason\": str(x.get(\"reason\") or \"—\"), \"legs\": 0, \"wins\": 0, \"net\": 0.0})\n        r[\"legs\"] += 1\n        r[\"wins\"] += _f(x.get(\"net\")) > 0\n        r[\"net\"] += _f(x.get(\"net\"))\n    return sorted(by.values(), key=lambda r: -r[\"legs\"])\n\n\ndef time_of_day(trs: List[Dict[str, Any]]) -> tuple:\n    hours: Dict[int, Dict[str, Any]] = {}\n    wdays: Dict[int, Dict[str, Any]] = {}\n    for t in trs:\n        if not t[\"entry_ts\"]:\n            continue\n        d = datetime.fromtimestamp(t[\"entry_ts\"], IST)\n        for bucket, key in ((hours, d.hour), (wdays, d.weekday())):\n            b = bucket.setdefault(key, {\"key\": key, \"trades\": 0, \"wins\": 0, \"net\": 0.0})\n            b[\"trades\"] += 1\n            b[\"wins\"] += t[\"net\"] > 0\n            b[\"net\"] += t[\"net\"]\n    return sorted(hours.values(), key=lambda b: b[\"key\"]), sorted(wdays.values(), key=lambda b: b[\"key\"])\n\n\n# ── the page ───────────────────────────────────────────────────────────\ndef subtabs(view: str, d_from: str, d_to: str, picked: Iterable[str]) -> str:\n    keep = [(\"device\", k) for k in picked]\n    return '<div class=\"subtabs\">' + \"\".join(\n        f'<a href=\"/day?{urlencode([(\"from\", d_from), (\"to\", d_to), (\"view\", k)] + keep)}\"{\" class=on\" if k == view else \"\"}>{n}</a>'\n        for k, n in VIEWS) + '</div>'\n\n\ndef _hold(s: Optional[float]) -> str:\n    if s is None:\n        return \"—\"\n    m = int(round(s / 60))\n    return f\"{m // 1440}d {m % 1440 // 60}h\" if m >= 1440 else f\"{m // 60}h {m % 60:02d}m\" if m >= 60 else f\"{m}m\"\n\n\ndef _pct(v: Optional[float]) -> str:\n    return \"—\" if v is None else f\"{v:.1f}%\"\n\n\ndef _x(v: Optional[float]) -> str:\n    return \"—\" if v is None else f\"{v:.2f}\"\n\n\ndef _tile(label: str, value: str, sub: str = \"\") -> str:\n    from pages import e\n    return (f'<div class=\"k\"><small>{e(label)}</small><div class=\"v\">{value}</div>'\n            + (f'<div class=\"s\">{sub}</div>' if sub else \"\") + \"</div>\")\n\n\ndef _wr(wins: int, n: int) -> str:\n    return _pct(wins / n * 100 if n else None)\n\n\ndef equity_svg(days: List[Dict[str, Any]], w: int = 1000, h: int = 300) -> tuple:\n    \"\"\"The running net after charges, one point a day, with the drawdown under it.\"\"\"\n    from pages import inr\n    if not days:\n        return \"\", \"\"\n    eq, run, peak, dds = [], 0.0, 0.0, []\n    for d in days:\n        run += d[\"net\"]\n        peak = max(peak, run)\n        eq.append(run)\n        dds.append(run - peak)\n    L, R, T, B = 92, 14, 14, 30\n    lo, hi = min(eq + [0.0]), max(eq + [0.0])\n    rng = (hi - lo) or 1.0\n    n = len(eq)\n\n    def X(i):\n        return L + (i / (n - 1) * (w - L - R) if n > 1 else (w - L - R) / 2)\n\n    def Y(v):\n        return T + (hi - v) / rng * (h - T - B)\n\n    line = \"M\" + \" L\".join(f\"{X(i):.1f},{Y(v):.1f}\" for i, v in enumerate(eq))\n    z = Y(0.0)\n    col = \"#39ff8c\" if eq[-1] >= 0 else \"#ff4d6d\"\n    grid = \"\".join(f'<line x1=\"{L}\" x2=\"{w - R}\" y1=\"{Y(v):.1f}\" y2=\"{Y(v):.1f}\" stroke=\"#3b2a6e\" stroke-dasharray=\"2 4\"/>'\n                   f'<text x=\"{L - 8}\" y=\"{Y(v) + 4:.1f}\" text-anchor=\"end\" fill=\"#a493d6\" font-size=\"12\">{inr(v, False)}</text>'\n                   for v in sorted({hi, lo, 0.0}))\n    ticks = sorted({0, n // 2, n - 1})\n    xl = \"\".join(f'<text x=\"{X(i):.1f}\" y=\"{h - 8}\" text-anchor=\"middle\" fill=\"#a493d6\" font-size=\"12\">'\n                 f'{datetime.strptime(days[i][\"day\"], \"%Y-%m-%d\").strftime(\"%d %b %y\")}</text>' for i in ticks)\n    main = (f'<svg class=\"eqc\" viewBox=\"0 0 {w} {h}\" role=\"img\" aria-label=\"Equity curve\">{grid}'\n            f'<path d=\"{line} L{X(n - 1):.1f},{z:.1f} L{X(0):.1f},{z:.1f} Z\" fill=\"{col}\" fill-opacity=\"0.12\"/>'\n            f'<path d=\"{line}\" fill=\"none\" stroke=\"{col}\" stroke-width=\"2.2\" stroke-linejoin=\"round\"/>'\n            f'<circle cx=\"{X(n - 1):.1f}\" cy=\"{Y(eq[-1]):.1f}\" r=\"4\" fill=\"{col}\"/>{xl}</svg>')\n    dlo = min(dds + [0.0]) or -1.0\n    h2 = 110\n\n    def Y2(v):\n        return 10 + v / dlo * (h2 - 20)\n\n    dline = \"M\" + \" L\".join(f\"{X(i):.1f},{Y2(v):.1f}\" for i, v in enumerate(dds))\n    dd = (f'<svg class=\"eqc\" viewBox=\"0 0 {w} {h2}\" role=\"img\" aria-label=\"Drawdown\">'\n          f'<line x1=\"{L}\" x2=\"{w - R}\" y1=\"10\" y2=\"10\" stroke=\"#3b2a6e\"/>'\n          f'<text x=\"{L - 8}\" y=\"14\" text-anchor=\"end\" fill=\"#a493d6\" font-size=\"12\">₹0</text>'\n          f'<text x=\"{L - 8}\" y=\"{h2 - 6}\" text-anchor=\"end\" fill=\"#a493d6\" font-size=\"12\">{inr(dlo)}</text>'\n          f'<path d=\"{dline} L{X(n - 1):.1f},10 L{X(0):.1f},10 Z\" fill=\"#ff4d6d\" fill-opacity=\"0.25\"/>'\n          f'<path d=\"{dline}\" fill=\"none\" stroke=\"#ff4d6d\" stroke-width=\"1.6\"/></svg>')\n    return main, dd\n\n\ndef render(view: str, sums: List[Dict[str, Any]], legs: List[Dict[str, Any]], d_from: str, d_to: str) -> str:\n    from pages import e, money\n    days = daily(sums)\n    trs = trades(legs, d_from, d_to)\n    note = ('<p class=\"foot\">By day = each machine\\'s Daily Summary (its last snapshot of the day), net = booked − '\n            'charges. By trade = the trade legs closed in the period, net after charges where the machine has them; '\n            'legs of one strategy entered in the same second are one trade. Open legs are not counted.</p>')\n    if not days and not trs:\n        return '<div class=\"box\"><p class=\"empty\">No snapshot or trade in this period.</p></div>'\n    if view == \"kpis\":\n        k = kpis(days, trs)\n        b, w = k[\"best\"], k[\"worst\"]\n        dd = k[\"dd\"]\n        tiles_day = \"\".join([\n            _tile(\"Net after charges\", money(k[\"net\"]), f'booked {money(k[\"booked\"])} · charges {money(-k[\"charges\"])}'),\n            _tile(\"Trading days\", str(k[\"days\"]), f'{k[\"win_days\"]} up · {k[\"loss_days\"]} down'),\n            _tile(\"Win days\", _pct(k[\"win_day_pct\"])),\n            _tile(\"Avg per trading day\", money(k[\"avg_day\"]) if k[\"avg_day\"] is not None else \"—\"),\n            _tile(\"Avg up day\", money(k[\"avg_win_day\"]) if k[\"avg_win_day\"] is not None else \"—\"),\n            _tile(\"Avg down day\", money(k[\"avg_loss_day\"]) if k[\"avg_loss_day\"] is not None else \"—\"),\n            _tile(\"Best day\", money(b[\"net\"]) if b else \"—\", e(b[\"day\"]) if b else \"\"),\n            _tile(\"Worst day\", money(w[\"net\"]) if w else \"—\", e(w[\"day\"]) if w else \"\"),\n            _tile(\"Profit factor (days)\", _x(k[\"pf_days\"])),\n            _tile(\"Max drawdown\", money(-dd[\"dd\"]) if dd[\"dd\"] else \"₹0\",\n                  f'{e(dd[\"peak_day\"] or \"start\")} → {e(dd[\"low_day\"])}' if dd[\"dd\"] else \"\"),\n            _tile(\"Return ÷ Max DD\", _x(k[\"ret_dd\"])),\n            _tile(\"Up / down streak (days)\", f'{k[\"win_streak\"]} / {k[\"loss_streak\"]}')])\n        tiles_tr = \"\".join([\n            _tile(\"Trades\", str(k[\"trades\"]), f'net {money(k[\"t_net\"])}'),\n            _tile(\"Win rate\", _pct(k[\"t_win_pct\"])),\n            _tile(\"Expectancy / trade\", money(k[\"expectancy\"]) if k[\"expectancy\"] is not None else \"—\"),\n            _tile(\"Profit factor (trades)\", _x(k[\"pf_trades\"])),\n            _tile(\"Win / Loss size\", _x(k[\"win_loss_size\"]),\n                  f'avg win {money(k[\"avg_win\"]) if k[\"avg_win\"] is not None else \"—\"} · avg loss '\n                  f'{money(k[\"avg_loss\"]) if k[\"avg_loss\"] is not None else \"—\"}'),\n            _tile(\"Largest win\", money(k[\"largest_win\"]) if k[\"largest_win\"] is not None else \"—\"),\n            _tile(\"Largest loss\", money(k[\"largest_loss\"]) if k[\"largest_loss\"] is not None else \"—\"),\n            _tile(\"Max win / loss streak\", f'{k[\"t_win_streak\"]} / {k[\"t_loss_streak\"]}'),\n            _tile(\"Avg hold\", _hold(k[\"avg_hold\"]), f'median {_hold(k[\"median_hold\"])}'),\n            _tile(\"Avg hold (wins)\", _hold(k[\"avg_hold_win\"])),\n            _tile(\"Avg hold (losses)\", _hold(k[\"avg_hold_loss\"]))])\n        return (f'<div class=\"box\"><h4>BY DAY</h4><div class=\"kgrid\">{tiles_day}</div></div>'\n                f'<div class=\"box mt\"><h4>BY TRADE</h4><div class=\"kgrid\">{tiles_tr}</div></div>' + note)\n    if view == \"equity\":\n        if not days:\n            return '<div class=\"box\"><p class=\"empty\">No Daily Summary in this period.</p></div>'\n        main, dd = equity_svg(days)\n        end = sum(d[\"net\"] for d in days)\n        return (f'<div class=\"box\"><h4>EQUITY CURVE <span class=\"muted\">net after charges, day by day</span> '\n                f'<span class=\"r\">End: {money(end)}</span></h4><div class=\"pad\">{main}</div></div>'\n                f'<div class=\"box mt\"><h4>DRAWDOWN <span class=\"muted\">below the last high</span></h4>'\n                f'<div class=\"pad\">{dd}</div></div>' + note)\n    if view == \"strategies\":\n        rows = \"\".join(\n            f'<tr><td><b>{e(s[\"name\"])}</b></td><td class=\"r\">{s[\"closed\"]}</td><td class=\"r\">{money(s[\"booked\"])}</td>'\n            f'<td class=\"r\">{s[\"days\"]}</td><td class=\"r\">{_wr(s[\"win_days\"], s[\"days\"])}</td>'\n            f'<td class=\"r\">{money(s[\"best\"]) if s[\"best\"] is not None else \"—\"}</td>'\n            f'<td class=\"r\">{money(s[\"worst\"]) if s[\"worst\"] is not None else \"—\"}</td>'\n            f'<td class=\"r\">{s[\"trades\"]}</td><td class=\"r\">{_wr(s[\"wins\"], s[\"trades\"])}</td>'\n            f'<td class=\"r\">{money(s[\"t_net\"]) if s[\"trades\"] else \"—\"}</td></tr>' for s in strategies(sums, trs))\n        return ('<div class=\"box\"><div class=\"tbl\"><table><tr><th>Strategy</th><th class=\"r\">Closed</th>'\n                '<th class=\"r\">Booked</th><th class=\"r\">Days</th><th class=\"r\">Win days</th><th class=\"r\">Best day</th>'\n                '<th class=\"r\">Worst day</th><th class=\"r\">Trades</th><th class=\"r\">Win rate</th>'\n                f'<th class=\"r\">Net (trades)</th></tr>{rows}</table></div></div>'\n                '<p class=\"foot\">Closed, Booked, days: Daily Summary, before charges. Trades, Win rate, Net: trade legs, '\n                'after charges.</p>')\n    if view == \"exits\":\n        cl = closed_legs(legs, d_from, d_to)\n        rows = \"\".join(f'<tr><td><b>{e(r[\"reason\"])}</b></td><td class=\"r\">{r[\"legs\"]}</td>'\n                       f'<td class=\"r\">{_wr(r[\"wins\"], r[\"legs\"])}</td><td class=\"r\">{money(r[\"net\"])}</td>'\n                       f'<td class=\"r\">{money(r[\"net\"] / r[\"legs\"])}</td></tr>' for r in exit_reasons(cl))\n        return ('<div class=\"box\"><div class=\"tbl\"><table><tr><th>Exit reason</th><th class=\"r\">Legs</th>'\n                f'<th class=\"r\">Won</th><th class=\"r\">Net</th><th class=\"r\">Avg / leg</th></tr>{rows}</table></div></div>'\n                '<p class=\"foot\">Every closed leg, by the reason it closed; net after charges where the machine has them.</p>'\n                if rows else '<div class=\"box\"><p class=\"empty\">No closed trade legs in this period.</p></div>')\n    if view == \"time\":\n        hrs, wds = time_of_day(trs)\n        if not hrs:\n            return '<div class=\"box\"><p class=\"empty\">No closed trades in this period.</p></div>'\n\n        def tbl(head, items, name):\n            return (f'<div class=\"box mt\"><h4>{head}</h4><div class=\"tbl\"><table><tr><th>{head.title()}</th>'\n                    '<th class=\"r\">Trades</th><th class=\"r\">Win rate</th><th class=\"r\">Net</th><th class=\"r\">Avg / trade</th></tr>'\n                    + \"\".join(f'<tr><td><b>{name(b[\"key\"])}</b></td><td class=\"r\">{b[\"trades\"]}</td>'\n                              f'<td class=\"r\">{_wr(b[\"wins\"], b[\"trades\"])}</td><td class=\"r\">{money(b[\"net\"])}</td>'\n                              f'<td class=\"r\">{money(b[\"net\"] / b[\"trades\"])}</td></tr>' for b in items)\n                    + '</table></div></div>')\n        return (tbl(\"ENTRY HOUR\", hrs, lambda hh: f\"{hh:02d}:00–{hh:02d}:59\")\n                + tbl(\"WEEKDAY\", wds, lambda i: WEEKDAYS[i])\n                + '<p class=\"foot\">Trades by the hour and weekday they were entered (IST); net after charges.</p>')\n    if view in (\"weekly\", \"monthly\"):\n        ps = periods(days, view)\n        rows = \"\".join(\n            f'<tr><td><b>{e(p[\"label\"])}</b></td><td class=\"r\">{p[\"days\"]}</td><td class=\"r\">{p[\"win_days\"]} / {p[\"loss_days\"]}</td>'\n            f'<td class=\"r\">{p[\"closed\"]}</td><td class=\"r\">{money(p[\"booked\"])}</td><td class=\"r\">{money(-p[\"charges\"])}</td>'\n            f'<td class=\"r\">{money(p[\"net\"])}</td><td class=\"r\">{money(p[\"cum\"])}</td></tr>' for p in ps)\n        return (f'<div class=\"box\"><div class=\"tbl\"><table><tr><th>{\"Week\" if view == \"weekly\" else \"Month\"}</th>'\n                '<th class=\"r\">Trading days</th><th class=\"r\">Up / down days</th><th class=\"r\">Closed</th>'\n                '<th class=\"r\">Booked</th><th class=\"r\">Charges</th><th class=\"r\">Net after charges</th>'\n                f'<th class=\"r\">Running net</th></tr>{rows}</table></div></div>'\n                '<p class=\"foot\">From each machine\\'s Daily Summary, newest first.</p>'\n                if rows else '<div class=\"box\"><p class=\"empty\">No Daily Summary in this period.</p></div>')\n    return \"\"\n"
}

args = sys.argv[1:]


def say(m):
    print(m, flush=True)


def die(m):
    say("✗ " + m)
    sys.exit(1)


repo = os.getcwd()
if "--repo" in args:
    repo = os.path.abspath(args[args.index("--repo") + 1])
if not os.path.isdir(os.path.join(repo, "backend")) or not os.path.isdir(os.path.join(repo, "monitor_server")):
    die(f"{repo} is not the scalp-app repo — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")


def rp(rel):
    return os.path.join(repo, rel)


def read(rel):
    with open(rp(rel), encoding="utf-8") as f:
        return f.read()


def write(rel, s):
    os.makedirs(os.path.dirname(rp(rel)), exist_ok=True)
    with open(rp(rel), "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def bak(rel):
    return rp(rel) + f".bak-{FENCE}"


def mirror(rel, s):
    """The desktop build copy (git-ignored), when that tree exists."""
    for src, dst in BUILD_COPIES.items():
        if rel.startswith(src) and os.path.isdir(rp(dst)):
            write(dst + rel[len(src):], s)


TARGETS = sorted(set(EDITS) | set(SPANS))

if "--rollback" in args:
    n = 0
    for rel in TARGETS:
        if os.path.exists(bak(rel)):
            shutil.move(bak(rel), rp(rel))
            mirror(rel, read(rel))
            n += 1
    for rel in NEW_FILES:
        if os.path.exists(rp(rel)):
            os.remove(rp(rel))
            n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

if PARENT and PARENT not in read(PARENT_FILE):
    die(f"parent fence {PARENT} not found in {PARENT_FILE}")
if all(FENCE in read(rel) for rel in TARGETS) and all(os.path.exists(rp(rel)) for rel in NEW_FILES):
    say("already applied — nothing to do")
    sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + TARGETS + list(NEW_FILES), cwd=repo, capture_output=True, text=True).stdout
dirty = [ln for ln in st.splitlines() if ln[:2].strip() and ln[:2] != "??"]
if dirty and "--force" not in args:
    die("uncommitted changes in a target file (an M is a stop sign):\n" + "\n".join(dirty) + "\n  commit or stash them, or --force")
for rel, spans in SPANS.items():
    s = read(rel)
    if FENCE in s:
        continue
    for start, end, _new in spans:
        if s.count(start) != 1 or s.count(end) != 1 or s.index(start) > s.index(end):
            die(f"{rel}: the block to replace is not where expected ({s.count(start)} start / {s.count(end)} end markers)")
for rel, eds in EDITS.items():
    s = read(rel)
    for old, new, count in eds:
        if new in s:
            continue
        if s.count(old) != count:
            die(f"{rel}: expected {count} occurrence(s) of an anchor, found {s.count(old)}:\n{old[:200]}")
say("preflight ok")

for rel in TARGETS:
    s = read(rel)
    if not os.path.exists(bak(rel)):
        shutil.copy2(rp(rel), bak(rel))
    if rel in SPANS and FENCE not in s:
        for start, end, new in SPANS[rel]:
            a, b = s.index(start), s.index(end)
            s = s[:a] + new + s[b:]
    for old, new, count in EDITS.get(rel, []):
        if new not in s:
            s = s.replace(old, new)
    write(rel, s)
    mirror(rel, s)
    say(f"  ✓ {rel}")
for rel, content in NEW_FILES.items():
    write(rel, content)
    mirror(rel, content)
    if rel.startswith("scripts/"):
        os.chmod(rp(rel), 0o755)
    say(f"  ✓ {rel} (new)")

if "--skip-tests" not in args:
    home = tempfile.mkdtemp(prefix="apply_" + FENCE.lower() + "_home_")
    env = dict(os.environ, HOME=home, USERPROFILE=home, SCALP_TEST_MODE="1", TMPDIR=home)
    failed = []
    for cwd, cmd in TESTS:
        say(f"  test {' '.join(cmd)}  (in {cwd})")
        env["PYTHONPATH"] = rp(cwd)
        r = subprocess.run([sys.executable if c == "python3" else c for c in cmd], cwd=rp(cwd), env=env,
                           capture_output=True, text=True, timeout=1200)
        if r.returncode != 0:
            failed.append(" ".join(cmd))
            say(r.stdout[-4000:] + r.stderr[-2000:])
    shutil.rmtree(home, ignore_errors=True)
    if failed:
        die("tests failed: " + ", ".join(failed) + "  (files are patched; --rollback undoes)")
    say("tests passed")

say(f"\n✓ {FENCE} applied.")
