#!/usr/bin/env python3
# apply_fleet_web_hero.py — fence FLEET_WEB_HERO_20261218 (TD-296)
# 18 Dec 2026, asked by Anbu ("do the website's top next", after TD-294 / v12.0.95 did the app's Fleet page).
# The Fleet Monitor website's Fleet page gets the same top as the app: the fleet MTM as the one big number; Closed /
# Open / From high under it; the NIFTY / BANKNIFTY tickers; the day's chart of the fleet's line (all machines added
# up) with the picked index dashed on a right-hand % scale; a chip per machine (two or more machines) that adds that
# machine's own line; and Booked after charges, Open legs, Machines online, Alerts to acknowledge in a strip under
# it. The five boxes are gone. The site allows no inline script or style (CSP), so the chart is SVG drawn on the
# server and the picks are links in the page address (m = a machine, ix = the index lines); the live refresh asks
# for the same address and keeps them. Not kept between visits.
#
# App (ships with the next app release):
#   edit  backend/app/monitor/snapshot.py         the 5-second report carries NIFTY / BANKNIFTY last price and previous
#                                                  close, read from the app's index state in memory (no broker call)
# Fleet Monitor (goes live with ./monitor_server/deploy-monitor.command):
#   edit  monitor_server/store.py                 new table index_points: one point a minute per index, 09:15-15:30
#                                                  IST, today only, sane prices only; cleared with the MTM points
#   edit  monitor_server/pages.py                 the new top (hero_html, hero_chart, hero_picks) and its styles
#   edit  monitor_server/server.py                the Fleet route passes the picks and today's index line
# Either order works: until a machine on the new release reports, the website shows the fleet's line without tickers.
# Tests: backend/app/monitor/test_monitor_ship.py TC-MON-0052; monitor_server/test_monitor_server.py TC-MONSRV-0183…0186
#        (and TC-MONSRV-0047 now reads the new top's label instead of the old box).
# Run: python3 apply_fleet_web_hero.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "FLEET_WEB_HERO_20261218"
PARENTS = {'backend/app/monitor/snapshot.py': 'KITE_ATTN_HOURS_20261218',
 'backend/app/monitor/test_monitor_ship.py': 'KITE_ATTN_HOURS_20261218',
 'monitor_server/pages.py': 'KITE_ATTN_HOURS_20261218',
 'monitor_server/server.py': 'SETTINGS_FRESH_20261216',
 'monitor_server/store.py': 'VET_TIMELINE_LEGS_20261218',
 'monitor_server/test_monitor_server.py': 'KITE_ATTN_HOURS_20261218'}
EDITS = {'backend/app/monitor/snapshot.py': [('#   build() -> {"day", "market_open", "totals", "rows", "legs", "warnings"}\n',
                                      '#   build() -> {"day", "market_open", "totals", "rows", "legs", "warnings", "indices"}\n'
                                      '#\n'
                                      "# ── FLEET_WEB_HERO_20261218 ── (TD-296) `indices`: NIFTY / BANKNIFTY last price and previous close as the app's own\n"
                                      '# index badges show them (MarketIndicesState, in memory: no broker call). The portal keeps one point a minute\n'
                                      "# from them to draw the market behind the fleet's MTM on the website.\n"),
                                     ('\ndef _pick(d: Dict[str, Any], keys) -> Dict[str, Any]:\n',
                                      '\n'
                                      'INDEX_KEYS = ("NIFTY", "BANKNIFTY")   # ── FLEET_WEB_HERO_20261218 ──\n'
                                      '\n'
                                      '\n'
                                      'def indices() -> Dict[str, Any]:\n'
                                      '    """── FLEET_WEB_HERO_20261218 ── {"NIFTY": {"ltp", "prev_close"}, …} for an index whose both numbers are known and\n'
                                      '    above zero; {} when the index state cannot be read. Never raises."""\n'
                                      '    try:\n'
                                      '        from app.marketdata.market_indices_state import MarketIndicesState\n'
                                      '        snap = MarketIndicesState.snapshot() or {}\n'
                                      '    except Exception:\n'
                                      '        return {}\n'
                                      '    out = {}\n'
                                      '    for idx in INDEX_KEYS:\n'
                                      '        s = snap.get(idx) if isinstance(snap, dict) else None\n'
                                      '        ltp, prev = (s or {}).get("ltp"), (s or {}).get("prev_close")\n'
                                      '        if all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in (ltp, prev)):\n'
                                      '            out[idx] = {"ltp": round(float(ltp), 2), "prev_close": round(float(prev), 2)}\n'
                                      '    return out\n'
                                      '\n'
                                      '\n'
                                      'def _pick(d: Dict[str, Any], keys) -> Dict[str, Any]:\n'),
                                     ('                "vps": os.getenv("SCALP_SUPERVISED", "").strip().lower() == "systemd"}   # ── REMOTE_UPDATE_20261216 '
                                      '──\n',
                                      '                "vps": os.getenv("SCALP_SUPERVISED", "").strip().lower() == "systemd",   # ── REMOTE_UPDATE_20261216 '
                                      '──\n'
                                      '                "indices": indices()}   # ── FLEET_WEB_HERO_20261218 ──\n')],
 'backend/app/monitor/test_monitor_ship.py': [('      and td_broken.get("trading_day") is None and "rows" in td_broken, (snap.get("trading_day"), td_holiday, '
                                               'td_broken))\n'
                                               'F.get_fleet_today = lambda: (_ for _ in ()).throw(RuntimeError("db gone"))\n',
                                               '      and td_broken.get("trading_day") is None and "rows" in td_broken, (snap.get("trading_day"), td_holiday, '
                                               'td_broken))\n'
                                               '# ── FLEET_WEB_HERO_20261218 ── (TD-296) the index prices go with the snapshot, read from memory (no broker '
                                               'call)\n'
                                               'import app.marketdata.market_indices_state as MIS   # noqa: E402\n'
                                               '_real_mis = MIS.MarketIndicesState.snapshot\n'
                                               'MIS.MarketIndicesState.snapshot = classmethod(lambda cls: {\n'
                                               '    "NIFTY": {"ltp": 25744.684, "prev_close": 25660.0, "change": 84.68, "change_pct": 0.33},\n'
                                               '    "BANKNIFTY": {"ltp": None, "prev_close": 63581.0, "change": None, "change_pct": None},\n'
                                               '    "SENSEX": {"ltp": 1.0, "prev_close": 1.0}})\n'
                                               'ix_ok = snapshot.build().get("indices")\n'
                                               'MIS.MarketIndicesState.snapshot = classmethod(lambda cls: {"NIFTY": {"ltp": True, "prev_close": 25660.0},\n'
                                               '                                                            "BANKNIFTY": {"ltp": 0, "prev_close": 63581.0}})\n'
                                               'ix_junk = snapshot.build().get("indices")\n'
                                               'MIS.MarketIndicesState.snapshot = classmethod(lambda cls: (_ for _ in ()).throw(RuntimeError("state gone")))\n'
                                               'ix_broken = snapshot.build()\n'
                                               'MIS.MarketIndicesState.snapshot = _real_mis\n'
                                               'check("TC-MON-0052 snapshot carries NIFTY / BANKNIFTY last price and previous close as the app\'s badges hold '
                                               'them "\n'
                                               '      "(rounded to paise); an index with a missing, zero or non-number price is left out, other indices are '
                                               'never "\n'
                                               '      "sent, and an index state that fails gives {} while the snapshot is still built",\n'
                                               '      ix_ok == {"NIFTY": {"ltp": 25744.68, "prev_close": 25660.0}} and ix_junk == {}\n'
                                               '      and ix_broken.get("indices") == {} and "rows" in ix_broken, (ix_ok, ix_junk, ix_broken))\n'
                                               'F.get_fleet_today = lambda: (_ for _ in ()).throw(RuntimeError("db gone"))\n')],
 'monitor_server/pages.py': [('CSS += ".eqc{width:100%;height:auto;display:block}"   # ── FLEET_DAY_ANALYTICS_20261215 ── the Day summary equity curve\n'
                              'CSS += sounds.WEB_CSS       # ── FLEET_SOUNDS_20261217 ── (TD-265) the ♪ button, its panel and what it played\n',
                              'CSS += ".eqc{width:100%;height:auto;display:block}"   # ── FLEET_DAY_ANALYTICS_20261215 ── the Day summary equity curve\n'
                              "# ── FLEET_WEB_HERO_20261218 ── (TD-296) the Fleet page's top (hero_html): figures left, chart right, the strip under them.\n"
                              '# A part of a row carries a left divider; the row is pulled left by one divider and the box clips it, so the part that\n'
                              '# starts a line shows none (as the app). The chart is drawn twice, wide and narrow, so its words stay readable on a phone.\n'
                              'CSS += """\n'
                              '.wh{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px 18px 12px}\n'
                              '.wh-top{display:flex;flex-wrap:wrap;gap:16px 26px;align-items:stretch}\n'
                              '.wh-l{flex:0 1 auto;max-width:500px;min-width:0;display:flex;flex-direction:column;gap:12px}\n'
                              '.wh-r{flex:999 1 480px;min-width:0;display:flex;flex-direction:column;justify-content:flex-end;gap:8px}\n'
                              '.wh-lab{display:flex;gap:8px;align-items:center;color:var(--dim);font-size:12.5px}\n'
                              '.wh-live{border:1px solid var(--fg);color:var(--fg);border-radius:4px;padding:0 5px;font:700 10.5px '
                              'var(--disp);letter-spacing:.08em}\n'
                              '.wh-big{font-size:68px;line-height:1;font-weight:750;letter-spacing:-2px;white-space:nowrap;font-variant-numeric:tabular-nums}\n'
                              '.wh-split{overflow:hidden}.wh-split>div{display:flex;flex-wrap:wrap;align-items:baseline;row-gap:4px;margin-left:-13px;font-size:17px;line-height:25px}\n'
                              '.wh-split '
                              '.p{display:inline-flex;gap:5px;align-items:baseline;white-space:nowrap;margin-left:6px;padding-left:6px;border-left:1px solid '
                              'var(--line)}\n'
                              '.wh-split small{font-size:9.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);font-weight:600}\n'
                              '.wh-split i{font-style:normal;font-size:13px}.wh-split b{font-weight:700;font-variant-numeric:tabular-nums}\n'
                              '.wh-split .g{color:var(--dim)}.wh-split .g2{color:var(--mut)}\n'
                              '.wh-ticks,.wh-ms{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.wh-ms{justify-content:flex-end}\n'
                              '.wh-t,.wh-m{display:inline-flex;gap:8px;align-items:center;border:1px solid var(--line2);border-radius:4px;padding:6px 11px;\n'
                              'background:var(--panel2);color:var(--fg);font-size:13px;white-space:nowrap}\n'
                              '.wh-t:hover,.wh-m:hover{text-decoration:none;border-color:var(--acc)}\n'
                              '.wh-t.on,.wh-m.on{background:var(--panel3);border-color:var(--mag);box-shadow:inset 0 -2px 0 var(--mag)}\n'
                              '.wh-m.off{opacity:.45;cursor:default}.wh-t b,.wh-m b{font-weight:650}.wh-t .n,.wh-m .n{font-variant-numeric:tabular-nums}\n'
                              '.wh-add{color:var(--dim);font-size:12px}\n'
                              '.wh-c{width:100%;height:auto;display:block;overflow:visible}.wh-c.nar{display:none}\n'
                              '.wh-empty{border:1px dashed var(--line);border-radius:10px;color:var(--dim);padding:60px 14px;text-align:center}\n'
                              '.wh-note{color:var(--dim);font-size:12px}\n'
                              '.wh-strip{overflow:hidden;border-top:1px solid var(--line);margin-top:14px}\n'
                              '.wh-strip>div{display:flex;flex-wrap:wrap;row-gap:12px;padding-top:12px;margin-left:-19px}\n'
                              '.ws{flex:1 1 180px;min-width:0;padding:0 18px;border-left:1px solid '
                              'var(--line);color:var(--fg)}a.ws:hover{text-decoration:none}\n'
                              '.ws small{display:block;color:var(--cyan);font-size:11px;letter-spacing:.08em;text-transform:uppercase}\n'
                              '.ws .v{font-size:22px;font-weight:750;margin-top:2px;white-space:nowrap;font-variant-numeric:tabular-nums}.ws '
                              '.s{color:var(--dim);font-size:11.5px}\n'
                              '@media '
                              '(max-width:700px){.wh{padding:12px}.wh-big{font-size:44px;letter-spacing:-1px}.wh-c.wide{display:none}.wh-c.nar{display:block}\n'
                              '.wh-ms{justify-content:flex-start}.wh-note{display:none}.ws{flex:1 1 40%}.ws .v{font-size:19px}}\n'
                              '"""\n'
                              'CSS += sounds.WEB_CSS       # ── FLEET_SOUNDS_20261217 ── (TD-265) the ♪ button, its panel and what it played\n'),
                             ('    """Sum of the machines\' per-minute MTM, each carried forward from its last point."""\n'
                              '    keys = [k for k in keys if series.get(k)]\n',
                              '    """Sum of the machines\' per-minute MTM, each carried forward from its last point."""\n'
                              '    return [v for _, v in _fleet_path(series, keys)]   # ── FLEET_WEB_HERO_20261218 ── the same sum, with its minutes\n'
                              '\n'
                              '\n'
                              'def _fleet_path(series: Dict[str, List[tuple]], keys: Iterable[str]) -> List[tuple]:\n'
                              '    """── FLEET_WEB_HERO_20261218 ── [(minute, fleet MTM)]: the machines\' per-minute MTM added up, each carried forward\n'
                              '    from its last point."""\n'
                              '    keys = [k for k in keys if series.get(k)]\n'),
                             ('        out.append(sum(last.values()))\n', '        out.append((m, sum(last.values())))\n'),
                             ('def fleet_page(user, devs, snaps, unacked, now, today, channel: str = "Telegram",   # ── FLEET_SWITCH_LABEL_20261127 ── '
                              'channel\n'
                              '               attention=(), series=None, feed=(), partial: bool = False,\n'
                              '               min_version: Optional[str] = None) -> str:   # ── FLEET_OUTDATED_WIDE_20261130 ──\n'
                              '    """── FLEET_PORTAL_REDESIGN_20261127 ── fleet boxes, Needs attention, machines × strategies, live feed."""\n'
                              '    series = series or {}\n'
                              '    labels = {d["key"]: d["label"] for d in devs}\n'
                              '    total_mtm = total_booked = total_risk = 0.0\n',
                              "# ── FLEET_WEB_HERO_20261218 ── (TD-296) the Fleet page's top, as the app's (TD-294, option A): the fleet MTM as the big\n"
                              "# number, Closed / Open / From high, the NIFTY / BANKNIFTY tickers, the day's chart (the app's CalmChart, drawn here as\n"
                              '# SVG: the page allows no inline script or style), machines added to the chart on request, and the four other figures\n'
                              "# in a strip. The chart's choices live in the page address (m = a machine, ix = the index lines), so the live refresh,\n"
                              '# which asks for the same address, keeps them; nothing is kept in the browser.\n'
                              'HERO_OPEN, HERO_CLOSE = 555, 930                                   # 09:15 … 15:30 IST\n'
                              'INDEX_COLOR = {"NIFTY": "#5FA8D3", "BANKNIFTY": "#D9A441"}         # the app\'s (CalmHero INDEX_COLOR)\n'
                              'MACHINE_COLORS = ("#9B8AFB", "#2DD4BF", "#FB923C", "#94A3B8", "#F472B6")   # the app\'s (FleetHero MACHINE_COLORS)\n'
                              'C_UP, C_DOWN, C_LINE, C_MUTED, C_PANEL = "#39ff8c", "#ff4d6d", "#3b2a6e", "#a493d6", "#160c3a"\n'
                              '\n'
                              '\n'
                              'def _px(v: Any) -> str:\n'
                              '    """An index price as the app\'s ticker prints it: Indian grouping, two decimals (25,744.68)."""\n'
                              '    x = round(float(v), 2)\n'
                              '    whole, frac = f"{abs(x):.2f}".split(".")\n'
                              '    return ("−" if x < 0 else "") + inr(int(whole), False).replace("₹", "") + "." + frac\n'
                              '\n'
                              '\n'
                              'def _pct(v: float) -> str:\n'
                              '    return f\'{"+" if v >= 0 else "−"}{abs(v):.2f}%\'\n'
                              '\n'
                              '\n'
                              'def _hm_min(m: int) -> str:\n'
                              '    return f"{int(m) // 60:02d}:{int(m) % 60:02d}"\n'
                              '\n'
                              '\n'
                              'def hero_picks(m_values: Optional[Iterable[str]], ix_value: Optional[str], devs) -> Dict[str, List[str]]:\n'
                              '    """What the chart shows, from the page address: m = a machine\'s own line (repeatable; only a machine in the fleet\n'
                              '    counts), ix = the index lines, comma-separated ("none" = no index line). Nothing given = no machine and NIFTY,\n'
                              '    as the app starts."""\n'
                              '    keys = {d["key"] for d in devs}\n'
                              '    m: List[str] = []\n'
                              '    for k in m_values or []:\n'
                              '        if k in keys and k not in m:\n'
                              '            m.append(k)\n'
                              '    if ix_value is None:\n'
                              '        ix = ["NIFTY"]\n'
                              '    else:\n'
                              '        want = {p.strip().upper() for p in str(ix_value).split(",")}\n'
                              '        ix = [x for x in INDEX_COLOR if x in want]\n'
                              '    return {"m": m[:20], "ix": ix}\n'
                              '\n'
                              '\n'
                              'def _picks_href(m: List[str], ix: List[str]) -> str:\n'
                              '    q = [("m", k) for k in m]\n'
                              '    if ix != ["NIFTY"]:\n'
                              '        q.append(("ix", ",".join(ix) or "none"))\n'
                              '    return "/?" + urlencode(q) if q else "/"\n'
                              '\n'
                              '\n'
                              'def _toggled(items: List[str], item: str, order: List[str]) -> List[str]:\n'
                              '    on = set(items) ^ {item}\n'
                              '    return [x for x in order if x in on]\n'
                              '\n'
                              '\n'
                              'def _swatch(color: str, dash: bool = False) -> str:\n'
                              '    da = \' stroke-dasharray="4 3"\' if dash else ""\n'
                              '    return (f\'<svg width="16" height="4" viewBox="0 0 16 4" aria-hidden="true"><line x1="0" x2="16" y1="2" y2="2" \'\n'
                              '            f\'stroke="{color}" stroke-width="2.5"{da}/></svg>\')\n'
                              '\n'
                              '\n'
                              'def hero_chart(lines, overlays, now_min: int, w: int = 1000, h: int = 240, compact: bool = False, cls: str = "wide") -> str:\n'
                              '    """The app\'s CalmChart as one SVG: the day from 09:15 to now (a young session is not a short line in an empty box);\n'
                              "    the fleet's line solid in its sign colour, a picked machine's thinner in its own colour; an index dashed, as % from\n"
                              "    yesterday's close on its own scale on the right; a dot at each line's end and, with more than one line, its name\n"
                              '    there (the highest above its dot, the rest stacked below). "" when there is nothing to draw."""\n'
                              '    drawn = [ln for ln in lines if ln.get("path")]\n'
                              '    ovs = [dict(o, pct=[(m, (p - o["prev"]) / o["prev"] * 100) for m, p in o["path"]])\n'
                              '           for o in overlays if o.get("prev") and len(o.get("path") or []) > 1]\n'
                              '    if not drawn and not ovs:\n'
                              '        return ""\n'
                              '    x0, last = HERO_OPEN, HERO_OPEN\n'
                              '    for p in [ln["path"] for ln in drawn] + [o["path"] for o in ovs]:\n'
                              '        last = max(last, p[-1][0])\n'
                              '    x1 = min(HERO_CLOSE, max(last, min(now_min, HERO_CLOSE), HERO_OPEN + 15))\n'
                              '    vals = [v for ln in drawn for _, v in ln["path"]] + [0.0]\n'
                              '    a, b = min(vals), max(vals)\n'
                              '    pad = (b - a or 1000) * 0.1\n'
                              '    lo, hi = a - pad, b + pad\n'
                              '    pv = [v for o in ovs for _, v in o["pct"]] + [0.0]\n'
                              '    pa, pb = min(pv), max(pv)\n'
                              '    ppad = max(0.05, (pb - pa) * 0.12)\n'
                              '    plo, phi = pa - ppad, pb + ppad\n'
                              '    right = (44 if compact else 54) if ovs else 0\n'
                              '    pw, axis, fs = w - right, 24, 11 if compact else 12\n'
                              '\n'
                              '    def X(m):\n'
                              '        return (m - x0) / max(1, x1 - x0) * pw\n'
                              '\n'
                              '    def Y(v):\n'
                              '        return 6 + (h - 12) * (hi - v) / ((hi - lo) or 1)\n'
                              '\n'
                              '    def YP(v):\n'
                              '        return 6 + (h - 12) * (phi - v) / ((phi - plo) or 1)\n'
                              '\n'
                              '    def d(path, y=Y):\n'
                              '        pts = [(m, v) for m, v in path if x0 <= m <= x1]\n'
                              '        return " ".join(f\'{"L" if i else "M"}{X(m):.1f},{y(v):.1f}\' for i, (m, v) in enumerate(pts))\n'
                              '\n'
                              '    aria = ", ".join([f\'{ln["label"]} {inr(ln["path"][-1][1])}\' for ln in drawn]\n'
                              '                     + [f\'{o["label"]} {_pct(o["pct"][-1][1])} from yesterday\\\'s close\' for o in ovs])\n'
                              '    out = [f\'<svg class="wh-c {cls}" viewBox="0 0 {w} {h + axis}" role="img" data-chart="{cls}" \'\n'
                              '           f\'aria-label="{e(f"MTM today, {_hm_min(x0)} to {_hm_min(x1)}: {aria}")}">\']\n'
                              '    if drawn:\n'
                              '        out.append(f\'<line x1="0" x2="{pw}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="{C_LINE}" stroke-width="1"/>\')\n'
                              '    for o in ovs:\n'
                              '        out.append(f\'<path data-overlay="{e(o["key"])}" d="{d(o["pct"], YP)}" fill="none" stroke="{o["color"]}" \'\n'
                              '                   \'stroke-width="1.5" stroke-dasharray="5 4" stroke-opacity="0.9"/>\')\n'
                              '    for ln in drawn:\n'
                              '        if not ln.get("primary"):\n'
                              '            out.append(f\'<path data-line="{e(ln["key"])}" d="{d(ln["path"])}" fill="none" stroke="{ln["color"]}" \'\n'
                              '                       \'stroke-width="1.75" stroke-linejoin="round"/>\')\n'
                              '    for ln in drawn:\n'
                              '        if ln.get("primary"):\n'
                              '            out.append(f\'<path data-line="{e(ln["key"])}" d="{d(ln["path"])}" fill="none" stroke="{ln["color"]}" \'\n'
                              '                       \'stroke-width="2.5" stroke-linejoin="round"/>\')\n'
                              '    order = sorted(drawn, key=lambda ln: (Y(ln["path"][-1][1]), 0 if ln.get("primary") else 1))\n'
                              '    for rank, ln in enumerate(order):\n'
                              '        m, v = ln["path"][-1]\n'
                              '        cx, cy = X(min(m, x1)), Y(v)\n'
                              '        if ln.get("primary"):\n'
                              '            out.append(f\'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.5" fill="{ln["color"]}"/>\')\n'
                              '        else:\n'
                              '            out.append(f\'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="{C_PANEL}" stroke="{ln["color"]}" '
                              'stroke-width="2"/>\')\n'
                              '        if len(drawn) > 1:\n'
                              '            ly = max(fs, min(h - 2, cy - 10 if rank == 0 else cy + 18 + (rank - 1) * 15))\n'
                              '            col = ln["color"] if ln.get("primary") else ln.get("label_color", C_MUTED)\n'
                              '            out.append(f\'<text data-end-label="{e(ln["key"])}" x="{pw - 14}" y="{ly:.1f}" text-anchor="end" fill="{col}" \'\n'
                              '                       f\'font-size="{fs}">{e(ln["label"])}</text>\')\n'
                              "    if ovs:   # top of the scale, 0 % (yesterday's close), the bottom when the index is below it: never two labels on one "
                              'another\n'
                              '        rng = phi - plo\n'
                              '        top, bot = phi - rng * 0.06, plo + rng * 0.06\n'
                              '        ticks = [top]\n'
                              '        if plo < 0 < phi and abs(top) > rng * 0.15:\n'
                              '            ticks.append(0.0)\n'
                              '        if bot < -0.05 and abs(bot) > rng * 0.15 and abs(bot - top) > rng * 0.15:\n'
                              '            ticks.append(bot)\n'
                              '        for v in ticks:\n'
                              '            t = "0%" if abs(v) < 0.005 else re.sub(r"(\\.\\d)\\d%", r"\\1%", _pct(v))\n'
                              '            out.append(f\'<text x="{w - 2}" y="{YP(v) + 4:.1f}" text-anchor="end" fill="{ovs[0]["color"]}" font-size="{fs - '
                              '1}">{t}</text>\')\n'
                              '    tks = [x0, round(x0 + (x1 - x0) / 3), round(x0 + 2 * (x1 - x0) / 3), x1]\n'
                              '    for i, m in enumerate(tks):\n'
                              '        txt = (_hm_min(HERO_CLOSE) if m >= HERO_CLOSE else f"Now {_hm_min(m)}") if i == 3 else _hm_min(m)\n'
                              '        anchor = "start" if i == 0 else "end" if i == 3 else "middle"\n'
                              '        out.append(f\'<text x="{X(m):.1f}" y="{h + axis - 6}" text-anchor="{anchor}" fill="{C_MUTED}" '
                              'font-size="{fs}">{txt}</text>\')\n'
                              '    return "".join(out) + "</svg>"\n'
                              '\n'
                              '\n'
                              'def hero_html(devs, series, indices, picks, now: float, mtm: float, real: Optional[float], unreal: Optional[float],\n'
                              '              mach_mtm: Dict[str, Any], strip: str) -> str:\n'
                              '    """The Fleet page\'s top (see HERO_OPEN): left the figures and tickers, right the machine chips and the chart, the\n'
                              '    strip under both. `real` / `unreal` = the fleet\'s closed and open P&L, None when they do not add up to `mtm`."""\n'
                              '    picks = picks or {"m": [], "ix": ["NIFTY"]}\n'
                              '    indices = indices or {}\n'
                              '    dt_now = datetime.fromtimestamp(float(now), IST)\n'
                              '    now_min = dt_now.hour * 60 + dt_now.minute\n'
                              '    machines = sorted(devs, key=lambda d: (str(d.get("label") or "").lower(), str(d["key"])))\n'
                              '    order = [d["key"] for d in machines]\n'
                              '    color = {k: MACHINE_COLORS[i % len(MACHINE_COLORS)] for i, k in enumerate(order)}\n'
                              "    can_pick = len(machines) > 1   # with one machine its line is the fleet's\n"
                              '    fpath = _fleet_path(series, order)\n'
                              '    lines = [{"key": "fleet", "label": "Fleet", "path": fpath, "color": C_DOWN if round(mtm) < 0 else C_UP, "primary": True}]\n'
                              '    for k in picks["m"]:\n'
                              '        if can_pick and len(series.get(k) or []) > 1:\n'
                              '            lab = next(d["label"] for d in machines if d["key"] == k)\n'
                              '            lines.append({"key": "m:" + k, "label": lab, "path": list(series[k]), "color": color[k], "label_color": color[k]})\n'
                              '    ovs = [{"key": n, "label": n, "color": INDEX_COLOR[n], "prev": indices[n].get("prev_close"), "path": indices[n].get("path") '
                              'or []}\n'
                              '           for n in picks["ix"] if n in indices]\n'
                              '\n'
                              '    n = len(devs)\n'
                              '    label = "Fleet MTM today · " + ("no machine yet" if not n else "1 machine" if n == 1 else f"all {n} machines")\n'
                              '    parts = []\n'
                              '    if real is not None and round(real):\n'
                              '        parts.append(("closed", "Closed", "pos" if real > 0 else "neg", "▲" if real > 0 else "▼", inr(abs(real), False),\n'
                              '                      f\'Closed trades {"made" if real > 0 else "lost"} {inr(abs(real), False)}, before charges\'))\n'
                              '    if unreal is not None and round(unreal):\n'
                              '        parts.append(("open", "Open", "pos" if unreal > 0 else "neg", "▲" if unreal > 0 else "▼", inr(abs(unreal), False),\n'
                              '                      f\'Open positions are {"up" if unreal > 0 else "down"} {inr(abs(unreal), False)}\'))\n'
                              '    if fpath:\n'
                              '        off = max([v for _, v in fpath] + [mtm]) - mtm\n'
                              '        parts.append(("high", "From high", "g", "▼", inr(off, False), f"{inr(off, False)} below today\'s high") if off > 0.5\n'
                              '                     else ("high", "At today\'s high", "g", "", "", "At today\'s high"))\n'
                              '    split = ""\n'
                              '    if parts:\n'
                              '        split = (\'<div class="wh-split"><div data-testid="fleet-hero-split">\' + "".join(\n'
                              '            f\'<span class="p" data-part="{pid}" title="{e(tt)}"><small>{k}</small>\'\n'
                              '            + (f\'<i class="{c}">{ar}</i><b class="{"g2" if c == "g" else c}">{v}</b>\' if v else "") + "</span>"\n'
                              '            for pid, k, c, ar, v, tt in parts) + "</div></div>")\n'
                              '    ticks = []\n'
                              '    for name in INDEX_COLOR:\n'
                              '        ix = indices.get(name) or {}\n'
                              '        ltp, prev = ix.get("ltp"), ix.get("prev_close")\n'
                              '        if not ltp or not prev:\n'
                              '            continue\n'
                              '        on = name in picks["ix"]\n'
                              '        pct = (ltp - prev) / prev * 100\n'
                              '        ticks.append(f\'<a class="wh-t{" on" if on else ""}" data-index="{name}" aria-pressed="{"true" if on else "false"}" \'\n'
                              '                     f\'href="{e(_picks_href(picks["m"], _toggled(picks["ix"], name, list(INDEX_COLOR))))}" \'\n'
                              '                     f\'title="{"Take" if on else "Put"} {name} {"off" if on else "on"} the chart">{_swatch(INDEX_COLOR[name], '
                              "True)}'\n"
                              '                     f\'<b>{name}</b><span class="n">{_px(ltp)}</span><span class="n {"pos" if pct >= 0 else '
                              '"neg"}">{_pct(pct)}</span></a>\')\n'
                              '    chips = ""\n'
                              '    if can_pick:\n'
                              '        cs = []\n'
                              '        for d in machines:\n'
                              '            k = d["key"]\n'
                              '            fig = f\'<span class="n">{money(mach_mtm[k])}</span>\' if mach_mtm.get(k) is not None else ""\n'
                              '            if len(series.get(k) or []) > 1:\n'
                              '                on = k in picks["m"]\n'
                              '                cs.append(f\'<a class="wh-m{" on" if on else ""}" data-machine="{e(k)}" aria-pressed="{"true" if on else '
                              '"false"}" \'\n'
                              '                          f\'href="{e(_picks_href(_toggled(picks["m"], k, order), picks["ix"]))}">{_swatch(color[k])}\'\n'
                              '                          f\'<b>{e(d["label"])}</b>{fig}</a>\')\n'
                              '            else:\n'
                              '                cs.append(f\'<span class="wh-m off" data-machine="{e(k)}" aria-disabled="true" title="No line for this machine '
                              'today yet">\'\n'
                              '                          f\'{_swatch(color[k])}<b>{e(d["label"])}</b>{fig}</span>\')\n'
                              '        chips = \'<div class="wh-ms" data-testid="fleet-hero-machines"><span class="wh-add">Add a machine</span>\' + '
                              '"".join(cs) + "</div>"\n'
                              '    wide = hero_chart(lines, ovs, now_min, 820, 230, False, "wide")   # drawn at about its own size on a laptop: words stay '
                              'readable\n'
                              '    chart = (wide + hero_chart(lines, ovs, now_min, 420, 150, True, "nar")) if wide else \\\n'
                              '        \'<div class="wh-empty">The day\\\'s line starts at the first order.</div>\'\n'
                              '    drawn_ovs = [o["label"] for o in ovs if o["prev"] and len(o["path"]) > 1]\n'
                              '    note = (f\'<div class="wh-note">Dashed: {" and ".join(drawn_ovs)} % from yesterday\\\'s close, on the right scale.</div>\'\n'
                              '            if drawn_ovs else "")\n'
                              '    return (\'<section class="wh" data-testid="fleet-hero"><div class="wh-top"><div class="wh-l">\'\n'
                              '            f\'<div class="wh-lab"><span class="wh-live">LIVE</span>{label}</div>\'\n'
                              '            f\'<div class="wh-big" data-testid="fleet-hero-figure">{money(mtm)}</div>{split}\'\n'
                              '            + (f\'<div class="wh-ticks">{"".join(ticks)}</div>\' if ticks else "")\n'
                              '            + f\'</div><div class="wh-r">{chips}{chart}{note}</div></div>\'\n'
                              '            f\'<div class="wh-strip"><div data-testid="fleet-hero-strip">{strip}</div></div></section>\')\n'
                              '\n'
                              '\n'
                              'def _ws(label: str, value: str, sub: str = "", href: str = "") -> str:\n'
                              '    """── FLEET_WEB_HERO_20261218 ── one figure of the strip under the top."""\n'
                              '    tag = "a" if href else "div"\n'
                              '    at = f\' href="{href}"\' if href else ""\n'
                              '    return (f\'<{tag} class="ws"{at}><small>{e(label)}</small>\'\n'
                              '            f\'<div class="v">{value}</div>\' + (f\'<div class="s">{sub}</div>\' if sub else "") + f"</{tag}>")\n'
                              '\n'
                              '\n'
                              'def fleet_page(user, devs, snaps, unacked, now, today, channel: str = "Telegram",   # ── FLEET_SWITCH_LABEL_20261127 ── '
                              'channel\n'
                              '               attention=(), series=None, feed=(), partial: bool = False,\n'
                              '               min_version: Optional[str] = None,   # ── FLEET_OUTDATED_WIDE_20261130 ──\n'
                              "               indices=None, picks=None) -> str:    # ── FLEET_WEB_HERO_20261218 ── index lines; the chart's choices\n"
                              '    """── FLEET_PORTAL_REDESIGN_20261127 ── fleet boxes, Needs attention, machines × strategies, live feed."""\n'
                              '    series = series or {}\n'
                              '    labels = {d["key"]: d["label"] for d in devs}\n'
                              '    total_mtm = total_booked = total_risk = 0.0\n'
                              '    total_real = total_unreal = 0.0   # ── FLEET_WEB_HERO_20261218 ── Closed / Open\n'),
                             ('        total_mtm += float(tot.get("gross") or 0)   # ── FLEET_MTM_AND_SUMMARY_20261127 ── MTM, as the app\'s headline\n'
                              '        total_booked += booked_net(tot) or 0.0 if tot else 0.0\n',
                              '        total_mtm += float(tot.get("gross") or 0)   # ── FLEET_MTM_AND_SUMMARY_20261127 ── MTM, as the app\'s headline\n'
                              '        total_real += float(tot.get("realised") or 0)     # ── FLEET_WEB_HERO_20261218 ──\n'
                              '        total_unreal += float(tot.get("unrealised") or 0)\n'
                              '        total_booked += booked_net(tot) or 0.0 if tot else 0.0\n'),
                             ('    # ── boxes\n'
                              '    fleet_line = _fleet_series(series, [d["key"] for d in devs])\n'
                              '    un_total = sum(unacked.values())\n'
                              '    oldest = min((a["ts"] for a in attention), default=None)\n'
                              '    hero = (\'<div class="hero">\'\n'
                              '            f\'<div class="k big"><div><small>Fleet MTM today · LIVE</small><div class="v">{money(total_mtm)}</div>\'\n'
                              '            f\'<div class="s">realised + open, before charges</div></div>{spark(fleet_line, 180, 46, "pos" if total_mtm >= 0 '
                              'else "neg")}</div>\'\n'
                              '            + _kpi("Booked after charges", money(total_booked), "closed trades")\n'
                              '            + _kpi("Open legs", str(total_open), f"risk to stops {inr(total_risk)}" if risk_known and total_open else "across '
                              'the fleet")\n'
                              '            + _kpi("Machines online", f\'{online} <span class="muted">/ {len(devs)}</span>\',\n'
                              '                   " · ".join(x for x in (e(", ".join(offline_names[:3]) + (" not reporting" if offline_names else "")) or "all '
                              'reporting",\n'
                              '                                          f"{n_old} out of date" if n_old else "") if x))   # ── FLEET_OUTDATED_WIDE_20261130 '
                              '──\n'
                              '            + _kpi("Alerts to acknowledge", f\'<span class="{"neg" if un_total else ""}">{un_total}</span>\',\n'
                              '                   f"oldest {hm(oldest)}" if oldest else "none")\n'
                              "            + '</div>')\n",
                              "    # ── the top: the app's hero for the fleet (── FLEET_WEB_HERO_20261218 ──, TD-296; was five boxes)\n"
                              '    un_total = sum(unacked.values())\n'
                              '    oldest = min((a["ts"] for a in attention), default=None)\n'
                              '    strip = (_ws("Booked after charges", money(total_booked), "closed trades")\n'
                              '             + _ws("Open legs", str(total_open), f"risk to stops {inr(total_risk)}" if risk_known and total_open else "across '
                              'the fleet")\n'
                              '             + _ws("Machines online", f\'{online} <span class="muted">/ {len(devs)}</span>\',\n'
                              '                   " · ".join(x for x in (e(", ".join(offline_names[:3]) + (" not reporting" if offline_names else "")) or "all '
                              'reporting",\n'
                              '                                          f"{n_old} out of date" if n_old else "") if x))   # ── FLEET_OUTDATED_WIDE_20261130 '
                              '──\n'
                              '             + _ws("Alerts to acknowledge", f\'<span class="{"neg" if un_total else ""}">{un_total}</span>\',\n'
                              '                   f"oldest {hm(oldest)}" if oldest else "none", "/alerts?unacked=1&amp;days=7"))\n'
                              '    split_ok = abs(total_real + total_unreal - total_mtm) < 0.01   # the parts make the whole, or they are left out\n'
                              '    hero = hero_html(devs, series, indices, picks, now, total_mtm, total_real if split_ok else None,\n'
                              '                     total_unreal if split_ok else None,\n'
                              '                     {m["d"]["key"]: (m["tot"].get("gross") if m["tot"] else None) for m in mach}, strip)\n')],
 'monitor_server/server.py': [('    return pages.fleet_page(u, store.devices(), store.snapshots(), store.unacked_counts(now - 7 * 86400),\n'
                               '                            now, today, relay.target_label(),\n'
                               '                            attention=attention, series=store.mtm_series(today),\n'
                               '                            feed=store.events(today, None, store.KNOWN_KINDS, limit=12), partial=_partial(request),\n'
                               '                            min_version=_min_version(now))   # ── FLEET_OUTDATED_WIDE_20261130 ──\n',
                               '    devs = store.devices()\n'
                               "    # ── FLEET_WEB_HERO_20261218 ── (TD-296) the chart's choices from the address; the index lines from the machines' reports\n"
                               '    picks = pages.hero_picks(request.query_params.getlist("m"), request.query_params.get("ix"), devs)\n'
                               '    return pages.fleet_page(u, devs, store.snapshots(), store.unacked_counts(now - 7 * 86400),\n'
                               '                            now, today, relay.target_label(),\n'
                               '                            attention=attention, series=store.mtm_series(today),\n'
                               '                            feed=store.events(today, None, store.KNOWN_KINDS, limit=12), partial=_partial(request),\n'
                               '                            min_version=_min_version(now),   # ── FLEET_OUTDATED_WIDE_20261130 ──\n'
                               '                            indices=store.index_series(today), picks=picks)\n')],
 'monitor_server/store.py': [('CREATE INDEX IF NOT EXISTS ledger_entry_day ON ledger (entry_day);\n"""\n\n',
                              'CREATE INDEX IF NOT EXISTS ledger_entry_day ON ledger (entry_day);\n'
                              "-- ── FLEET_WEB_HERO_20261218 ── (TD-296) NIFTY / BANKNIFTY, one point a minute, from the machines' snapshots\n"
                              'CREATE TABLE IF NOT EXISTS index_points (\n'
                              '  idx TEXT NOT NULL, day TEXT NOT NULL, minute INTEGER NOT NULL, price REAL NOT NULL, prev_close REAL NOT NULL,\n'
                              '  PRIMARY KEY (idx, day, minute));\n'
                              '"""\n'
                              'INDEX_NAMES = ("NIFTY", "BANKNIFTY")   # ── FLEET_WEB_HERO_20261218 ──\n'
                              'INDEX_OPEN_MIN, INDEX_CLOSE_MIN = 555, 930   # 09:15 … 15:30 IST\n'
                              '\n'
                              '\n'
                              'def _index_point(v: Any) -> Optional[tuple]:\n'
                              '    """── FLEET_WEB_HERO_20261218 ── (price, previous close) from a snapshot\'s index entry, or None: both numbers, above\n'
                              '    zero, and the price within 20 % of the previous close (an index never moves that far in a day: anything else is\n'
                              '    a bad reading, not the market)."""\n'
                              '    if not isinstance(v, dict):\n'
                              '        return None\n'
                              '    ltp, prev = v.get("ltp"), v.get("prev_close")\n'
                              '    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0 and x == x and x != float("inf")\n'
                              '               for x in (ltp, prev)):\n'
                              '        return None\n'
                              '    return (float(ltp), float(prev)) if abs(ltp - prev) <= 0.2 * prev else None\n'
                              '\n'),
                             ('                      (device_key, day, d.hour * 60 + d.minute, float(gross)))\n'
                              '        for lg in (snap.get("legs") or [])[:1000]:\n',
                              '                      (device_key, day, d.hour * 60 + d.minute, float(gross)))\n'
                              "        # ── FLEET_WEB_HERO_20261218 ── the market's minute, from whichever machine reported last in it (09:15–15:30 IST,\n"
                              '        # today only); an app older than v12.0.97 sends no `indices` and adds nothing\n'
                              '        ix = snap.get("indices")\n'
                              '        if isinstance(ix, dict) and day == ist_day(now):\n'
                              '            d = datetime.fromtimestamp(now, IST)\n'
                              '            m = d.hour * 60 + d.minute\n'
                              '            if INDEX_OPEN_MIN <= m <= INDEX_CLOSE_MIN:\n'
                              '                for name in INDEX_NAMES:\n'
                              '                    pt = _index_point(ix.get(name))\n'
                              '                    if pt:\n'
                              '                        c.execute("INSERT OR REPLACE INTO index_points (idx, day, minute, price, prev_close) VALUES '
                              '(?,?,?,?,?)",\n'
                              '                                  (name, day, m, pt[0], pt[1]))\n'
                              '        for lg in (snap.get("legs") or [])[:1000]:\n'),
                             ('\ndef day_summaries(day: str) -> List[Dict[str, Any]]:\n',
                              '\n'
                              'def index_series(day: str) -> Dict[str, Dict[str, Any]]:\n'
                              '    """── FLEET_WEB_HERO_20261218 ── (TD-296) {"NIFTY": {"path": [(minute, price), …], "ltp", "prev_close"}, …} for the\n'
                              '    day: the last point\'s price and previous close are the ticker\'s. An index with no point today is left out."""\n'
                              '    out: Dict[str, Dict[str, Any]] = {}\n'
                              '    for r in _rows("SELECT idx, minute, price, prev_close FROM index_points WHERE day=? ORDER BY idx, minute", (day,)):\n'
                              '        o = out.setdefault(r["idx"], {"path": []})\n'
                              '        o["path"].append((int(r["minute"]), float(r["price"])))\n'
                              '        o["ltp"], o["prev_close"] = float(r["price"]), float(r["prev_close"])\n'
                              '    return out\n'
                              '\n'
                              '\n'
                              'def day_summaries(day: str) -> List[Dict[str, Any]]:\n'),
                             ('        c.execute("DELETE FROM mtm_points WHERE day < ?", (ist_day(now - KEEP_MTM_DAYS * 86400),))   # ── '
                              'FLEET_LIVE_5S_20261127 ──\n',
                              '        c.execute("DELETE FROM mtm_points WHERE day < ?", (ist_day(now - KEEP_MTM_DAYS * 86400),))   # ── '
                              'FLEET_LIVE_5S_20261127 ──\n'
                              '        c.execute("DELETE FROM index_points WHERE day < ?", (ist_day(now - KEEP_MTM_DAYS * 86400),))   # ── '
                              'FLEET_WEB_HERO_20261218 ──\n')],
 'monitor_server/test_monitor_server.py': [('      and "Fleet MTM today · LIVE" in fl47 and "+₹6,240" in fl47, cardp[cardp.find("MTM today") - 50: '
                                            'cardp.find("MTM today") + 400])\n',
                                            '      and \'<span class="wh-live">LIVE</span>Fleet MTM today\' in fl47   # ── FLEET_WEB_HERO_20261218 ── the '
                                            "top's label (was a box)\n"
                                            '      and \'<div class="wh-big" data-testid="fleet-hero-figure"><span class="pos">+₹6,240</span>\' in fl47,\n'
                                            '      cardp[cardp.find("MTM today") - 50: cardp.find("MTM today") + 400])\n'),
                                           ('\nuv.should_exit = True\n',
                                            '\n'
                                            "# ── FLEET_WEB_HERO_20261218 ── (TD-296) the Fleet page's top, as the app's: index points, the top, the chart, "
                                            'the picks ──\n'
                                            'from datetime import datetime as _dt   # noqa: E402\n'
                                            '_ixd = "2020-01-06"\n'
                                            '_ix_at = lambda h, mi, sec=0: _dt(2020, 1, 6, h, mi, sec, tzinfo=store.IST).timestamp()   # noqa: E731\n'
                                            '_ixs = lambda ix: {"day": _ixd, "totals": {"gross": 1}, "rows": [], "indices": ix}   # noqa: E731\n'
                                            'store.store_snapshot("IX-T", _ixs({"NIFTY": {"ltp": 25600.0, "prev_close": 25660.0},\n'
                                            '                                   "BANKNIFTY": {"ltp": 63500.0, "prev_close": 63581.0}}), _ix_at(10, 0, 5))\n'
                                            'store.store_snapshot("IX-T", _ixs({"NIFTY": {"ltp": 25610.25, "prev_close": 25660.0}}), _ix_at(10, 0, 50))   # '
                                            'same minute: the last wins\n'
                                            'store.store_snapshot("IX-T", _ixs({"NIFTY": {"ltp": 25650.0, "prev_close": 25660.0},\n'
                                            '                                   "SENSEX": {"ltp": 80000.0, "prev_close": 80000.0}}), _ix_at(10, 1))   # '
                                            'another index: never kept\n'
                                            'for _bad in ({"ltp": 0, "prev_close": 25660.0}, {"ltp": True, "prev_close": 25660.0}, {"ltp": "25700", '
                                            '"prev_close": 25660.0},\n'
                                            '             {"ltp": 25700.0}, {"ltp": 31000.0, "prev_close": 25660.0}, {"ltp": float("nan"), "prev_close": '
                                            '25660.0}, "x", None):\n'
                                            '    store.store_snapshot("IX-T", _ixs({"NIFTY": _bad}), _ix_at(10, 2))   # a bad reading adds nothing\n'
                                            'store.store_snapshot("IX-T", _ixs({"NIFTY": {"ltp": 25500.0, "prev_close": 25660.0}}), _ix_at(9, 14))    # before '
                                            '09:15\n'
                                            'store.store_snapshot("IX-T", _ixs({"NIFTY": {"ltp": 25500.0, "prev_close": 25660.0}}), _ix_at(15, 31))   # after '
                                            '15:30\n'
                                            'store.store_snapshot("IX-T", dict(_ixs({"NIFTY": {"ltp": 25500.0, "prev_close": 25660.0}}), day="2020-01-03"), '
                                            '_ix_at(10, 3))   # not today\n'
                                            'store.store_snapshot("IX-T", {"day": _ixd, "totals": {"gross": 1}, "rows": []}, _ix_at(10, 4))   # an app older '
                                            'than v12.0.97\n'
                                            'store.store_snapshot("IX-T", dict(_ixs({"NIFTY": {"ltp": 25700.0, "prev_close": 25660.0}}), error="feed down"), '
                                            '_ix_at(10, 5))\n'
                                            'ixser = store.index_series(_ixd)\n'
                                            'store.housekeeping()\n'
                                            'ixgone = store.index_series(_ixd)\n'
                                            'check("TC-MONSRV-0183 the portal keeps NIFTY / BANKNIFTY one point a minute from the machines\' reports, '
                                            '09:15–15:30 IST and "\n'
                                            '      "today only, the last report in a minute winning; the ticker is the last point; another index, a zero, '
                                            'non-number "\n'
                                            '      "or missing price, a price more than 20% from the previous close, a report from an older app or one that '
                                            'failed "\n'
                                            '      "adds nothing; old days are cleared with the MTM points",\n'
                                            '      ixser == {"NIFTY": {"path": [(600, 25610.25), (601, 25650.0)], "ltp": 25650.0, "prev_close": 25660.0},\n'
                                            '                "BANKNIFTY": {"path": [(600, 63500.0)], "ltp": 63500.0, "prev_close": 63581.0}} and ixgone == '
                                            '{},\n'
                                            '      (ixser, ixgone))\n'
                                            '\n'
                                            '_hnow = _dt(2027, 1, 15, 11, 0, tzinfo=store.IST).timestamp()\n'
                                            '_hday = "2027-01-15"\n'
                                            '_hdev = lambda k, lab: {"key": k, "label": lab, "enabled": 1, "relay": 1, "last_seen": _hnow}   # noqa: E731\n'
                                            '_hsnap = lambda g, r, u: {"day": _hday, "ts": _hnow, "market_open": 1, "data": {"totals": dict(   # noqa: E731\n'
                                            '    {"gross": g, "realised": r, "open_legs": 0}, **({} if u is None else {"unrealised": u})), "rows": []}}\n'
                                            'h_devs = [_hdev("K/1 ?", "Ravi <b>"), _hdev("K-2", "Anbu"), _hdev("K-3", "Idle")]\n'
                                            'h_snaps = {"K/1 ?": _hsnap(-2000, 3090.5, -5090.5), "K-2": _hsnap(-2791.5, 3000, -5791.5)}\n'
                                            'h_ser = {"K/1 ?": [(600, 500.0), (601, 1500.0), (602, -2000.0)], "K-2": [(600, 500.5), (601, 999.0), (602, '
                                            '-2791.5)]}\n'
                                            'h_ix = {"NIFTY": {"path": [(600, 25600.0), (601, 25650.0), (602, 25744.5)], "ltp": 25744.5, "prev_close": '
                                            '25660.0},\n'
                                            '        "BANKNIFTY": {"path": [(600, 63500.0), (601, 63700.0), (602, 63816.1)], "ltp": 63816.1, "prev_close": '
                                            '63581.0}}\n'
                                            'hp = lambda picks=None, devs=h_devs, snaps=h_snaps, ser=h_ser, ix=h_ix: pages.fleet_page(   # noqa: E731\n'
                                            '    U, devs, snaps, {}, _hnow, _hday, "Telegram", series=ser, indices=ix, picks=picks)\n'
                                            '_top = lambda html: html[html.index(\'<section class="wh"\'):html.index("</section>") + 10]   # noqa: E731\n'
                                            '_part = lambda html, pid: (re.search(r\'data-part="%s"[^>]*>(.*?)</span>\' % pid, html) or [None, None])[1]   # '
                                            'noqa: E731\n'
                                            'h0 = hp()\n'
                                            'h_old = hp(snaps={"K/1 ?": _hsnap(-2000, 3090.5, None), "K-2": _hsnap(-2791.5, 3000, -5791.5)})\n'
                                            'h_one = hp(devs=h_devs[1:2], snaps={"K-2": _hsnap(999, 999, 0)}, ser={"K-2": [(600, 500.0), (601, 999.0)]})\n'
                                            'h_none = hp(ser={}, ix={})\n'
                                            'check("TC-MONSRV-0184 the Fleet page\'s top is the app\'s hero for the fleet: the fleet MTM as the big number '
                                            'labelled with "\n'
                                            '      "the number of machines, then Closed / Open / From high (the high from the fleet\'s line), rupees rounded '
                                            'as "\n'
                                            '      "elsewhere on the site; the four other figures sit in a strip under it (Alerts to acknowledge opens '
                                            'Alerts); "\n'
                                            '      "the five boxes are gone; Closed / Open are left out when they do not add up to the MTM; with one machine '
                                            'at "\n'
                                            '      "its high it reads \'At today\'s high\'; with nothing yet the chart says the line starts at the first '
                                            'order",\n'
                                            '      \'<div class="wh-big" data-testid="fleet-hero-figure"><span class="neg">−₹4,792</span></div>\' in h0\n'
                                            '      and \'<span class="wh-live">LIVE</span>Fleet MTM today · all 3 machines\' in h0\n'
                                            '      and _part(h0, "closed") == \'<small>Closed</small><i class="pos">▲</i><b class="pos">₹6,090</b>\'\n'
                                            '      and _part(h0, "open") == \'<small>Open</small><i class="neg">▼</i><b class="neg">₹10,882</b>\'\n'
                                            '      and _part(h0, "high") == \'<small>From high</small><i class="g">▼</i><b class="g2">₹7,290</b>\'\n'
                                            '      and re.sub(r"<[^>]+>", " ", _top(h0)[_top(h0).index(\'data-testid="fleet-hero-strip">\') + '
                                            '31:]).split()[:16]\n'
                                            '      == ["Booked", "after", "charges", "+₹6,090", "closed", "trades", "Open", "legs", "0", "across", "the", '
                                            '"fleet",\n'
                                            '          "Machines", "online", "3", "/"]\n'
                                            '      and \'<a class="ws" href="/alerts?unacked=1&amp;days=7"><small>Alerts to acknowledge</small>\' in h0\n'
                                            '      and \'class="hero"\' not in h0 and "k big" not in h0\n'
                                            '      and _part(h_old, "closed") is None and _part(h_old, "open") is None and _part(h_old, "high") is not None\n'
                                            '      and "Fleet MTM today · 1 machine<" in h_one and _part(h_one, "high") == "<small>At today\'s high</small>"\n'
                                            '      and "fleet-hero-machines" not in h_one\n'
                                            '      and "The day\'s line starts at the first order." in h_none and "wh-ticks" not in h_none and "<svg '
                                            'class=\\"wh-c" not in h_none,\n'
                                            '      (_part(h0, "closed"), _part(h0, "open"), _part(h0, "high"), _part(h_one, "high"), _top(h0)[-900:]))\n'
                                            '_t0 = _top(h0)\n'
                                            '_tk = lambda html, n: re.search(r\'<a class="wh-t[^"]*" data-index="%s"[^>]*>.*?</a>\' % n, html).group(0)   # '
                                            'noqa: E731\n'
                                            '_chip = lambda html, k: re.search(r\'<(a|span) class="wh-m[^"]*" data-machine="%s"[^>]*>\' % '
                                            're.escape(pages.e(k)), html).group(0)   # noqa: E731\n'
                                            '_txt = lambda h: re.sub(r"<[^>]+>", "", h)   # noqa: E731\n'
                                            'h_pick = _top(hp({"m": ["K/1 ?", "K-2"], "ix": ["NIFTY", "BANKNIFTY"]}))\n'
                                            'h_noix = _top(hp({"m": [], "ix": []}))\n'
                                            'h_noprice = _top(hp(ix={}))\n'
                                            'check("TC-MONSRV-0185 the Fleet page\'s chart, as the app\'s: at first the fleet\'s line only, NIFTY dashed on a '
                                            'right-hand % "\n'
                                            '      "scale and its ticker pressed, each ticker with its price and % from yesterday\'s close; a chip per machine '
                                            'in name "\n'
                                            '      "order, a machine with no line today not pickable; picked machines add their own lines with their names at '
                                            'the "\n'
                                            '      "ends (plain text); each chip and ticker links to the same page with that one choice switched; no index '
                                            'line "\n'
                                            '      "when none is picked or no machine sends prices; the chart is drawn wide and narrow (phone)",\n'
                                            '      _t0.count(\'data-line="fleet"\') == 2 and \'data-line="m:\' not in _t0 and "data-end-label" not in _t0\n'
                                            '      and _t0.count(\'data-overlay="NIFTY"\') == 2 and \'data-overlay="BANKNIFTY"\' not in _t0\n'
                                            '      and \'data-chart="wide"\' in _t0 and \'data-chart="nar"\' in _t0\n'
                                            '      and "Dashed: NIFTY % from yesterday\'s close, on the right scale." in _t0\n'
                                            '      and _txt(_tk(_t0, "NIFTY")) == "NIFTY25,744.50+0.33%" and \'aria-pressed="true" href="/?ix=none"\' in '
                                            '_tk(_t0, "NIFTY")\n'
                                            '      and _txt(_tk(_t0, "BANKNIFTY")) == "BANKNIFTY63,816.10+0.37%"\n'
                                            '      and \'aria-pressed="false" href="/?ix=NIFTY%2CBANKNIFTY"\' in _tk(_t0, "BANKNIFTY")\n'
                                            '      and [m for m in re.findall(r\'data-machine="([^"]+)"\', _t0)] == ["K-2", "K-3", "K/1 ?"]\n'
                                            '      and _chip(_t0, "K-3").startswith(\'<span class="wh-m off"\')\n'
                                            '      and \'href="/?m=K%2F1+%3F"\' in _chip(_t0, "K/1 ?") and "<b>Ravi &lt;b&gt;</b>" in _t0\n'
                                            '      and h_pick.count(\'data-line="m:K/1 ?"\') == 2 and h_pick.count(\'data-line="m:K-2"\') == 2\n'
                                            '      and \'stroke="#FB923C"\' in h_pick and \'stroke="#9B8AFB"\' in h_pick\n'
                                            '      and sorted(re.findall(r\'data-end-label="([^"]+)"[^>]*>([^<]*)<\', h_pick)) == sorted(\n'
                                            '          [("fleet", "Fleet"), ("m:K/1 ?", "Ravi &lt;b&gt;"), ("m:K-2", "Anbu")] * 2)\n'
                                            '      and \'aria-pressed="true" href="/?m=K-2&amp;ix=NIFTY%2CBANKNIFTY"\' in _chip(h_pick, "K/1 ?")\n'
                                            '      and \'href="/?m=K%2F1+%3F&amp;m=K-2&amp;ix=BANKNIFTY"\' in _tk(h_pick, "NIFTY")\n'
                                            '      and h_pick.count("data-overlay=") == 4 and "Dashed: NIFTY and BANKNIFTY %" in h_pick\n'
                                            '      and "data-overlay" not in h_noix and \'aria-pressed="false" href="/"\' in _tk(h_noix, "NIFTY")\n'
                                            '      and "data-overlay" not in h_noprice and "wh-ticks" not in h_noprice and '
                                            'h_noprice.count(\'data-line="fleet"\') == 2,\n'
                                            '      (_tk(_t0, "NIFTY"), _chip(_t0, "K/1 ?"), _chip(h_pick, "K/1 ?"), '
                                            're.findall(r\'data-end-label="([^"]+)"[^>]*>([^<]*)<\', h_pick)))\n'
                                            '\n'
                                            "with store.conn() as _c:   # today's NIFTY as the machines' reports would have left it at 10:00–10:02\n"
                                            '    for _m, _p in ((600, 25600.0), (601, 25650.0), (602, 25744.5)):\n'
                                            '        _c.execute("INSERT OR REPLACE INTO index_points (idx, day, minute, price, prev_close) VALUES '
                                            '(?,?,?,?,?)",\n'
                                            '                   ("NIFTY", today, _m, _p, 25660.0))\n'
                                            '_keys = [d["key"] for d in store.devices()]\n'
                                            'r186 = {q: admin.get("/" + q).text for q in ("", "?ix=none", "?ix=banknifty,nifty", "?m=NOPE&m=" + _keys[0] + '
                                            '"&m=" + _keys[0])}\n'
                                            'r186p = admin.get("/?ix=none", headers={"X-Partial": "1"}).text\n'
                                            'csp = admin.get("/").headers.get("content-security-policy", "")\n'
                                            'check("TC-MONSRV-0186 the chart\'s choices come from the page address (m = a machine in the fleet, repeatable; ix '
                                            '= the "\n'
                                            '      "index lines, \'none\' for none; anything else ignored), so the live refresh, which asks for the same '
                                            'address, "\n'
                                            '      "keeps them; the index line is read from what the machines sent today; the top writes no inline script or '
                                            'style "\n'
                                            '      "(the site\'s CSP allows neither)",\n'
                                            '      pages.hero_picks(None, None, h_devs) == {"m": [], "ix": ["NIFTY"]}\n'
                                            '      and pages.hero_picks(["K-2", "NOPE", "K-2", "K-3"], "none", h_devs) == {"m": ["K-2", "K-3"], "ix": []}\n'
                                            '      and pages.hero_picks([], " banknifty ,x,NIFTY", h_devs) == {"m": [], "ix": ["NIFTY", "BANKNIFTY"]}\n'
                                            '      and pages.hero_picks([], "", h_devs)["ix"] == []\n'
                                            '      and \'data-index="NIFTY" aria-pressed="true"\' in r186[""] and \'data-overlay="NIFTY"\' in r186[""]\n'
                                            '      and \'data-index="NIFTY" aria-pressed="false"\' in r186["?ix=none"] and "data-overlay" not in '
                                            'r186["?ix=none"]\n'
                                            '      and "data-overlay" not in r186p and \'data-overlay="NIFTY"\' in r186["?ix=banknifty,nifty"]\n'
                                            '      and r186["?m=NOPE&m=" + _keys[0] + "&m=" + _keys[0]].count("NOPE") == 0\n'
                                            '      and all(" style=" not in _top(h) and "<script" not in _top(h) for h in (h0, hp({"m": ["K-2"], "ix": '
                                            '["NIFTY"]})))\n'
                                            '      and "script-src \'self\'" in csp and "\'unsafe-inline\'" not in csp.split("script-src")[1].split(";")[0],\n'
                                            '      ({k: v[v.find(\'data-index="NIFTY"\'):v.find(\'data-index="NIFTY"\') + 60] for k, v in r186.items()}, '
                                            'csp))\n'
                                            'uv.should_exit = True\n')]}
NEW = {}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_fleet_web_hero.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["monitor_server", "backend/app/monitor/test_monitor_ship.py"]
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def repo_map():
    for gen, a_ in (("scripts/gen_repo_map.py", []), ("scripts/regression/master_suite.py", ["refresh"])):
        g = os.path.join(repo, gen)
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {gen} {' '.join(a_)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", os.path.relpath(bak, repo))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel, body in NEW.items():
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", os.path.relpath(p, repo)); continue
            os.remove(p); n += 1
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = rd(p)
        if applied(cur, rel): print("  already applied:", os.path.relpath(p, repo)); continue
        if FENCE in cur: die(f"{os.path.relpath(p, repo)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done = []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    repo_map()
try:
    for p, cur, new in plan:
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="fleet_web_hero_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied. Commit the files listed above and this script. The app part ships with the next release; "
      "the portal part goes live with ./monitor_server/deploy-monitor.command.")
