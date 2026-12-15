#!/usr/bin/env python3
"""SUPPORT_RAIL_20261215 — Fleet Monitor Support: the Settings tab gets the app's side rail, one strategy at a time (TD-224 follow-up).

Anbu, 15 Dec: "Why the strategy names are not listed as side rail? The strategy fields are listed as a continuous list."
  • scripts/gen_support_schema.py also reads the app's rail from Settings.jsx: STRATEGY_META (name, sub), STRATEGY_ACCENT
    and the RAIL order → META / ACCENT / ORDER in monitor_server/support_schema.py (regenerated here; --check stays green).
  • monitor_server/pages.py: the Settings tab shows the GLOBAL switch, then the app's rail on the left (licensed strategies in
    the app's order; accent bar, mode dot, name, id · codename · mode; switched-off ones fold into "Others" from two up) and ONE
    strategy's settings on the right — ?s=<id>, default the first in rail order that is not OFF. The strategy header is the
    app's: id chip, name, sub, mode chip, Save changes.
  • monitor_server/server.py: ?s= is read for the Settings tab; Save comes back to the same strategy.
Tests: TC-MONSRV-0123, 0124; 0111 / 0114 / 0115 / 0119 fetch the strategy they look at.
Usage: python3 apply_support_rail.py [--repo PATH] [--skip-tests] [--force] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'SUPPORT_RAIL_20261215'
PARENT = 'SUPPORT_MIRROR_20261215'
PARENT_FILE = 'monitor_server/pages.py'
TESTS = [
 [
  "monitor_server",
  [
   "python3",
   "test_monitor_server.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {
 "monitor_server/pages.py": [
  [
   "def _mirror(sid: str, cfg: Dict[str, Any], csrf: str, save_act: str, mode_key: str, modes: List[str]) -> str:",
   "def humanize_app(k: str) -> str:",
   "def _mode_cls(mode: Any) -> str:\n    m = str(mode or \"\").upper()\n    return \"live\" if m in (\"LIVE\", \"PAPER_LIVE\") else \"off\" if m in (\"\", \"OFF\") else \"paper\"\n\n\ndef _mode_label(mode: Any) -> str:\n    m = str(mode or \"OFF\").upper()\n    return \"PAPER+LIVE\" if m == \"PAPER_LIVE\" else m\n\n\ndef _rail(sids: List[str], cfgs: Dict[str, Any], pick: str, mode_key: str, href: str) -> str:\n    \"\"\"── SUPPORT_RAIL_20261215 ── the app's Settings rail: one row per strategy in the app's order (accent bar, mode\n    dot, name, id · codename · mode); switched-off ones fold into Others from two up, as the app does.\"\"\"\n    def row(sid: str) -> str:\n        cfg = cfgs.get(sid) or {}\n        name, _sub = support_schema.META.get(sid) or [sid, \"\"]\n        mode = cfg.get(mode_key)\n        ac = support_schema.ACCENT.get(sid, \"#7c6cf0\")\n        code = _codename(sid)\n        return (f'<a class=\"sr{\" on\" if sid == pick else \"\"}\" style=\"--ac:{e(ac)}\" href=\"{href}&s={e(sid)}\"><span class=\"bar\"></span>'\n                f'<span class=\"dot {_mode_cls(mode)}\"></span><span class=\"txt\"><span class=\"nm\">{e(name)}</span>'\n                f'<span class=\"sub\">{e(sid)}{(\" · \" + e(code)) if code else \"\"} · {e(_mode_label(mode))}</span></span></a>')\n    off = [s for s in sids if _mode_cls((cfgs.get(s) or {}).get(mode_key)) == \"off\"]\n    shown, others = (sids, []) if len(off) < 2 else ([s for s in sids if s not in off], off)\n    out = \"\".join(row(s) for s in shown)\n    if others:\n        out += (f'<details class=\"others\" data-k=\"others\"{\" open\" if pick in others else \"\"}><summary><span class=\"nm\">Others</span>'\n                f'<span class=\"sub\">{len(others)} switched off</span></summary>{\"\".join(row(s) for s in others)}</details>')\n    return f'<nav class=\"srail\">{out}</nav>'\n\n\ndef _mirror(sid: str, cfg: Dict[str, Any], csrf: str, save_act: str, mode_key: str, modes: List[str]) -> str:\n    \"\"\"One strategy as the app's Settings page shows it: the app's header (id chip, name, sub, mode chip, Save), then\n    its groups, fields and tables, every value editable; the keys the page does not show sit under 'Other settings in\n    the file'. Save sends only what changed.\"\"\"\n    groups = support_schema.SCHEMA.get(sid) or [{\"title\": \"Execution\", \"items\": [\n        {\"kind\": \"field\", \"label\": \"Mode\", \"helper\": \"OFF = no entry · PAPER = simulated · LIVE = real orders.\",\n         \"ctls\": [{\"ctl\": \"mode\", \"options\": list(modes), \"path\": mode_key}]}]}]\n    covered = set(support_schema.paths(sid)) | {mode_key}\n    body = \"\"\n    for g in groups:\n        items = \"\"\n        for it in g[\"items\"]:\n            if it[\"kind\"] == \"field\":\n                items += _field_html(it, cfg)\n            elif it[\"kind\"] == \"grid\":\n                items += _grid_html(it, cfg)\n            else:\n                items += f'<p class=\"mnote\">{e(it[\"text\"])}</p>'\n        body += f'<div class=\"mgroup\"><div class=\"mtitle\">{e(g[\"title\"])}</div>{items}</div>'\n    rest = [(k, v) for k, v in _flat(cfg) if k not in covered and not any(k.startswith(p + \".\") for p in covered)]\n    if rest:\n        trs = \"\".join(f'<tr><td>{e(support_labels.label(sid, k))}<div class=\"muted small\">{e(k)}</div></td><td>'\n                      + _ctl({\"ctl\": \"bool\" if isinstance(v, bool) else \"json\" if isinstance(v, (dict, list))\n                              else \"number\" if isinstance(v, (int, float)) else \"text\", \"path\": k}, cfg) + \"</td></tr>\" for k, v in rest)\n        body += (f'<details class=\"hist\" data-k=\"all:{e(sid)}\"><summary>Other settings in the file ({len(rest)}) — not on the app\\'s '\n                 f'Settings page</summary><div class=\"tbl\"><table>{trs}</table></div></details>')\n    name, sub = support_schema.META.get(sid) or [sid, \"\"]\n    code = _codename(sid)\n    mode = cfg.get(mode_key)\n    return (f'<form class=\"mir keep\" method=\"post\" action=\"{save_act}\">{csrf}<input type=\"hidden\" name=\"strategy\" value=\"{e(sid)}\">'\n            f'<div class=\"box\"><div class=\"mhead2\"><div class=\"mhl\"><span class=\"idchip\">{e(sid)}</span><b class=\"nm\">{e(name)}</b>'\n            f'<span class=\"muted small\">{e(sub)}{(\" · \" + e(code)) if code else \"\"}</span></div>'\n            f'<div class=\"mhr\"><span class=\"modechip {_mode_cls(mode)}\">{e(_mode_label(mode))}</span><button class=\"p\">Save changes</button></div></div>'\n            f'<div class=\"pad mcols\">{body}</div></div></form>')\n\n\ndef _settings_view(key: str, csrf: str, act: str, sreq: Optional[Dict[str, Any]], setres: Any, now: float,\n                   refreshing: bool = False, pick: Optional[str] = None) -> str:\n    \"\"\"The Settings tab laid out as the app's Settings page (SUPPORT_RAIL_20261215): the global switch on top, then\n    the app's rail of strategies on the left and ONE strategy's settings on the right (?s=<id>; default the first\n    strategy in the app's rail order that is not switched off), every value editable; the changes since the last read\n    listed on top.\"\"\"\n    out = \"\"\n    sets = setres if isinstance(setres, list) else ([setres] if setres else [])\n    if sets:\n        out += '<div class=\"box\">' + \"\".join(_support_result(r, now) for r in sets) + \"</div>\"\n    if sreq is None:\n        return out + '<div class=\"box\"><p class=\"empty\">No settings read yet. Press Read settings.</p></div>'\n    if sreq.get(\"status\") == \"pending\":\n        return out + ('<div class=\"box\"><div class=\"rbox\"><div class=\"warnbox\">⏳ Reading the settings from the machine… '\n                      f'(asked {ago(sreq[\"created\"], now)}; it answers within 5–30 s)</div></div></div>')\n    res = sreq.get(\"result\") or {}\n    if sreq.get(\"status\") == \"expired\" or not res.get(\"ok\"):\n        return out + f'<div class=\"box\">{_support_result(sreq, now)}</div>'\n    d = res.get(\"data\") or {}\n    gc = d.get(\"global_config\") or {}\n    modes = d.get(\"mode_values\") or [\"OFF\", \"PAPER\", \"LIVE\", \"PAPER_LIVE\"]\n    mode_key = d.get(\"mode_key\") or \"trade_execution_mode\"\n    ent = d.get(\"entitlements\") or {}\n    allowed = ent.get(\"strategies\") if isinstance(ent.get(\"strategies\"), list) else None   # no list → everything, as the app does\n    asof = f'as of {hms(sreq.get(\"result_at\"))} IST · v{e(d.get(\"version\") or \"?\")} · {e(d.get(\"ui_level\") or \"\")} user'\n    trade_on = gc.get(\"trade_on\")\n    flip = \"off\" if trade_on else \"on\"\n    base = act.rsplit(\"/\", 1)[0]\n    save_act = base + \"/save\"\n    href = base + \"?tab=settings\"\n    out += (f'<div class=\"box\"><h4>GLOBAL <span class=\"muted\">{asof}</span></h4><div class=\"pad srow\">'\n            f'<div>Trading switch: <b class=\"{\"up\" if trade_on else \"bad\"}\">{\"ON\" if trade_on else \"OFF\"}</b>'\n            f' <span class=\"muted small\">(global trade_on — OFF stops every strategy from entering)</span></div>'\n            f'<form class=\"inline\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"set\">'\n            f'<input type=\"hidden\" name=\"path\" value=\"global.trade_on\"><input type=\"hidden\" name=\"value\" value=\"{flip}\">'\n            f'<button class=\"{\"danger\" if trade_on else \"btn\"}\">Turn {flip}</button></form>'\n            f'<form class=\"inline\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"settings\"><button class=\"btn\">Read again</button></form>'\n            '</div>'\n            + ('<div class=\"pad\"><div class=\"warnbox\">⏳ reading the settings again from the machine (after a change; it answers within 5–30 s) — '\n               'what is shown is the copy from before</div></div>' if refreshing else '')\n            + '</div>')\n    cfgs = {s: c for s, c in (d.get(\"strategies\") or {}).items() if isinstance(c, dict)}\n    hidden = [s for s in cfgs if allowed is not None and \"*\" not in allowed and s not in allowed]\n    licensed = [s for s in cfgs if s not in hidden]\n    order = {s: i for i, s in enumerate(support_schema.ORDER)}\n    sids = sorted(licensed, key=lambda s: (order.get(s, 999), s))\n    if sids:\n        if pick not in sids:\n            pick = next((s for s in sids if _mode_cls(cfgs[s].get(mode_key)) != \"off\"), sids[0])\n        out += (f'<div class=\"slay\">{_rail(sids, cfgs, pick, mode_key, href)}'\n                f'<div class=\"sdetail\">{_mirror(pick, cfgs[pick], csrf, save_act, mode_key, modes)}</div></div>')\n    if hidden:\n        out += (f'<p class=\"muted small\">{len(hidden)} other strategy file{\"s\" if len(hidden) != 1 else \"\"} on the machine '\n                f'{\"are\" if len(hidden) != 1 else \"is\"} not in this licence and {\"are\" if len(hidden) != 1 else \"is\"} not shown: '\n                f'{e(\", \".join(sorted(hidden)))}.</p>')\n\n    def show(v: Any) -> str:\n        return (\"ON\" if v else \"OFF\") if isinstance(v, bool) else _val(v)\n    extra = \"\"\n    if d.get(\"app_settings\"):\n        rows = _flat(d[\"app_settings\"])\n        extra += (f'<details class=\"hist\" data-k=\"app\"><summary>App settings ({len(rows)})</summary><div class=\"tbl\"><table>'\n                  + \"\".join(f'<tr><td>{e(humanize_app(k))}<div class=\"muted small\">{e(k)}</div></td><td>{e(show(v))}</td></tr>' for k, v in rows)\n                  + \"</table></div></details>\")\n    if ent:\n        extra += (f'<details class=\"hist\" data-k=\"ent\"><summary>Licence entitlements</summary><div class=\"tbl\"><table>'\n                  + \"\".join(f'<tr><td class=\"muted\">{e(k)}</td><td>{e(show(v))}</td></tr>' for k, v in _flat(ent)) + \"</table></div></details>\")\n    if extra:\n        out += f'<div class=\"box mt\"><h4>MACHINE</h4><div class=\"pad\">{extra}</div></div>'\n    out += ('<p class=\"muted small\">Save changes sends only the fields you changed, one change at a time, each audited, backed up on the '\n            'machine and shown to the user in a banner naming you. Lots are clamped to the licence cap on the machine; a LIVE mode needs the '\n            'confirm box and a licence with live trading. A machine on an app older than 12.0.72 accepts the mode, lots and the trading '\n            'switch only.</p>')\n    return out\n\n\n"
  ]
 ]
}

EDITS = {
 "scripts/gen_support_schema.py": [
  [
   "MARK_B = \"}  # end SCHEMA\\n\"\n",
   "MARK_B = \"# end generated\\n\"   # ── SUPPORT_RAIL_20261215 ── SCHEMA, then META / ACCENT / ORDER (the app's rail)\n",
   1
  ],
  [
   "def render(schema):\n    import pprint\n    body = pprint.pformat(schema, width=130, sort_dicts=False)   # valid Python, not JSON (True / False)\n    return MARK_A + body[1:-1].strip(\"\\n \") + \",\\n\" + MARK_B\n",
   "def rail(src):\n    \"\"\"── SUPPORT_RAIL_20261215 ── the app's rail: STRATEGY_META (name, sub), STRATEGY_ACCENT, RAIL order.\"\"\"\n    meta_src = src[src.index(\"const STRATEGY_META = {\"): src.index(\"};\", src.index(\"const STRATEGY_META = {\"))]\n    meta = {m.group(1): [m.group(2), m.group(3)] for m in re.finditer(r'(\\w+):\\s*\\{ name: \"([^\"]*)\",\\s*sub: \"([^\"]*)\"', meta_src)}\n    acc_src = src[src.index(\"const STRATEGY_ACCENT = {\"): src.index(\"};\", src.index(\"const STRATEGY_ACCENT = {\"))]\n    accent = {m.group(1): m.group(2) for m in re.finditer(r'(\\w+):\\s*(?:colors\\.\\w+ \\?\\? )?\"(#[0-9a-fA-F]{6})\"', acc_src)}\n    rail_src = src[src.index(\"const RAIL = [\"): src.index(\"].filter\", src.index(\"const RAIL = [\"))]\n    order = [s for s in re.findall(r'\\{ id: \"(\\w+)\",', rail_src) if s != \"APP\"]\n    for v in meta.values():\n        v[1] = re.sub(r\"\\\\u([0-9a-fA-F]{4})\", lambda m: chr(int(m.group(1), 16)), v[1])   # JS \\u20B9 → ₹\n    return meta, accent, order\n\n\ndef render(schema, src=\"\"):\n    import pprint\n    body = pprint.pformat(schema, width=130, sort_dicts=False)   # valid Python, not JSON (True / False)\n    out = MARK_A + body[1:-1].strip(\"\\n \") + \",\\n}  # end SCHEMA\\n\"\n    if src:\n        meta, accent, order = rail(src)\n        out += (\"META = \" + pprint.pformat(meta, width=130, sort_dicts=False) + \"   # id → (name, sub) as the app's rail and header show them\\n\"\n                + \"ACCENT = \" + pprint.pformat(accent, width=130, sort_dicts=False) + \"   # the app's rail colours\\n\"\n                + \"ORDER = \" + pprint.pformat(order, width=130) + \"   # the app's rail order\\n\")\n    return out + MARK_B\n",
   1
  ],
  [
   "    new = cur[:a] + render(extract(SRC.read_text(encoding=\"utf-8\"))) + cur[b:]",
   "    src = SRC.read_text(encoding=\"utf-8\")\n    new = cur[:a] + render(extract(src), src) + cur[b:]",
   1
  ]
 ],
 "monitor_server/support_schema.py": [
  [
   "}  # end SCHEMA\n",
   "}  # end SCHEMA\nMETA = {'SCALP_V1': ['Scalp V1', 'NIFTY options · intraday'],\n 'SCALP_V3': ['Scalp V3', 'NIFTY options · intraday'],\n 'SCALP_V5': ['Scalp V5', 'NIFTY options · intraday'],\n 'IC_V1': ['Iron Condor V1', 'NIFTY weekly · time-entry · daily square-off'],\n 'IC_V2': ['Iron Condor V2', 'NIFTY weekly · time-entry'],\n 'IC_V4': ['Iron Condor V4', 'NIFTY weekly · Icarus + second condor + RSI hold'],\n 'TMA_V1': ['TMA V1', 'NIFTY weekly · trend credit spread'],\n 'TMA_V2': ['TMA V2', 'NIFTY weekly · 4-EMA stack credit spread'],\n 'VET_V1': ['VET V1', 'NIFTY 5m trend · buy or sell, intraday or carry'],\n 'ORB_V1': ['ORB V1', '15m ORB breakout · sealed · flat by 13:00'],\n 'EMC_V1': ['EMC V1', 'EMA 7/20 cross · sealed · flat by 15:15'],\n 'BRK_V1': ['BRK V1', '09:25 ₹180 breakout · SL 16 / TP 46 · EOD 15:15'],\n 'TSG_V1': ['TSG V1', 'NIFTY weekly · 09:16 time strangle'],\n 'BB_V1': ['BB V1', 'BANKNIFTY options'],\n 'BB_V2': ['BB V2', 'BANKNIFTY options'],\n 'HA_V1': ['Heikin Ashi', 'NIFTY options'],\n 'LVB_V1': ['LVB V1', 'Tripwire · your spot levels · conditions on the Levels page'],\n 'APP': ['App Settings', 'Notifications · sounds · pages']}   # id → (name, sub) as the app's rail and header show them\nACCENT = {'SCALP_V1': '#f59e0b',\n 'SCALP_V3': '#ec4899',\n 'SCALP_V5': '#06b6d4',\n 'BB_V1': '#3b82f6',\n 'BB_V2': '#3b82f6',\n 'HA_V1': '#14b8a6',\n 'IC_V1': '#14b8a6',\n 'IC_V2': '#6366f1',\n 'IC_V4': '#0ea5e9',\n 'LVB_V1': '#0ea5e9',\n 'TMA_V1': '#8b5cf6',\n 'TMA_V2': '#c084fc',\n 'VET_V1': '#34d399',\n 'ORB_V1': '#f59e0b',\n 'EMC_V1': '#e11d48',\n 'BRK_V1': '#fb923c',\n 'TSG_V1': '#d946ef'}   # the app's rail colours\nORDER = ['SCALP_V1',\n 'SCALP_V3',\n 'SCALP_V5',\n 'IC_V1',\n 'IC_V2',\n 'IC_V4',\n 'TMA_V1',\n 'TMA_V2',\n 'VET_V1',\n 'ORB_V1',\n 'EMC_V1',\n 'BRK_V1',\n 'TSG_V1',\n 'BB_V1',\n 'BB_V2',\n 'HA_V1',\n 'LVB_V1']   # the app's rail order\n# end generated\n",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "results = _settings_view(key, csrf, act, sreq, setres, now, refreshing)",
   "results = _settings_view(key, csrf, act, sreq, setres, now, refreshing, pick)   # ── SUPPORT_RAIL_20261215 ──",
   1
  ],
  [
   "devs=(), sreq=None, setres=None, refreshing=False) -> str:",
   "devs=(), sreq=None, setres=None, refreshing=False, pick=None) -> str:",
   1
  ],
  [
   "/* SUPPORT_MIRROR_20261215: the app's Settings page, mirrored */",
   "/* SUPPORT_MIRROR_20261215: the app's Settings page, mirrored */.slay{display:grid;grid-template-columns:236px minmax(0,1fr);gap:14px;align-items:start;margin-top:14px}@media(max-width:900px){.slay{grid-template-columns:1fr}}.srail{display:flex;flex-direction:column;gap:4px;position:sticky;top:62px}.sr{display:flex;align-items:center;gap:8px;padding:8px 10px 8px 12px;border-radius:8px;border:1px solid transparent;position:relative;overflow:hidden;text-decoration:none;color:var(--dim)}.sr:hover{text-decoration:none;background:rgba(255,255,255,.04)}.sr.on{background:color-mix(in srgb,var(--ac) 12%,transparent);border-color:color-mix(in srgb,var(--ac) 40%,transparent);color:#fff}.sr .bar{position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--ac);opacity:.55;border-radius:2px 0 0 2px}.sr.on .bar{opacity:1}.sr .dot{width:8px;height:8px;border-radius:50%;flex-shrink:0;background:var(--dim);box-shadow:0 0 6px rgba(164,147,214,.4)}.sr .dot.live{background:var(--up);box-shadow:0 0 6px rgba(57,255,140,.5)}.sr .dot.paper{background:#7c6cf0;box-shadow:0 0 6px rgba(124,108,240,.5)}.sr .txt{min-width:0;display:flex;flex-direction:column}.sr .nm{font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.sr .sub{font-size:9px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim);margin-top:2px}.others{border:1px dashed var(--line);border-radius:8px;padding:4px}.others summary{cursor:pointer;padding:6px 10px;display:flex;flex-direction:column;list-style:none}.others summary .nm{font-size:13px;font-weight:600;color:var(--dim)}.others summary .sub{font-size:9px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim)}.sdetail .mir .box{margin-top:0}.mhead2 .mhl{display:flex;align-items:center;gap:10px;min-width:0}.mhead2 .mhr{display:flex;align-items:center;gap:8px}.idchip{font-size:10px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim);border:1px solid var(--line);border-radius:4px;padding:3px 8px;background:var(--bg)}.mhead2 .nm{font-size:16px}.modechip{font-size:10px;letter-spacing:.08em;font-weight:700;border-radius:4px;padding:3px 8px;border:1px solid var(--line);color:var(--dim)}.modechip.live{color:var(--up);border-color:var(--up)}.modechip.paper{color:#b7adff;border-color:#7c6cf0}.sdetail{min-width:0}.sdetail .mcols{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}.sdetail .mgroup{min-width:0}@media(max-width:1200px){.sdetail .mcols{grid-template-columns:minmax(0,1fr)}}/* SUPPORT_RAIL_20261215: the app's Settings rail, one strategy at a time */",
   1
  ]
 ],
 "monitor_server/server.py": [
  [
   "sreq=sreq, setres=setres, refreshing=refreshing)",
   "sreq=sreq, setres=setres, refreshing=refreshing,\n                              pick=(request.query_params.get(\"s\") or \"\").strip().upper() or None)   # ── SUPPORT_RAIL_20261215 ──",
   1
  ],
  [
   "return RedirectResponse(f\"/machine/{key}/support?tab=settings\", status_code=303)",
   "return RedirectResponse(f\"/machine/{key}/support?tab=settings&s={sid}\", status_code=303)   # ── SUPPORT_RAIL_20261215 ──",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "s111b = admin.get(\"/machine/KEY-RAVI/support?tab=settings\").text",
   "s111b = admin.get(\"/machine/KEY-RAVI/support?tab=settings&s=VET_V1\").text   # SUPPORT_RAIL_20261215: one strategy at a time",
   1
  ],
  [
   "s114 = admin.get(\"/machine/KEY-RAVI/support?tab=settings\").text",
   "s114 = admin.get(\"/machine/KEY-RAVI/support?tab=settings&s=VET_V1\").text\ns115 = admin.get(\"/machine/KEY-RAVI/support?tab=settings&s=TMA_V2\").text   # SUPPORT_RAIL_20261215",
   1
  ],
  [
   "      \"At EOD, Daily\" in s114 and 'class=\"mtitle\">Legs (sell = monitored · hedge = follows)<' in s114 and \"Exits · Stop loss\" in s114\n      and 'name=\"f.cut_neg_mtm_eod\"' in s114 and '<option value=\"false\" selected>Carry all overnight</option>' in s114",
   "      \"At EOD, Daily\" in s115 and 'class=\"mtitle\">Legs (sell = monitored · hedge = follows)<' in s115 and \"Exits · Stop loss\" in s114\n      and 'name=\"f.cut_neg_mtm_eod\"' in s115 and '<option value=\"false\" selected>Carry all overnight</option>' in s115",
   1
  ],
  [
   "s119 = admin.get(\"/machine/KEY-RAVI/support?tab=settings\").text",
   "s119 = admin.get(\"/machine/KEY-RAVI/support?tab=settings&s=IC_V4\").text",
   1
  ],
  [
   "\n\nuv.should_exit = True\n",
   "\n# ── SUPPORT_RAIL_20261215: the app's Settings rail — one strategy at a time ──\nserver._ingest_hits.pop(\"KEY-RAVI\", None)   # the suite's ingests are far past the per-minute limit by now\nadmin.post(\"/machine/KEY-RAVI/support/ask\", data={\"csrf\": sup_csrf, \"kind\": \"settings\"})   # the Ionic answer again (0121 answered with sdata)\nfor q in [q for q in (ingest2(\"KEY-RAVI\", \"HW-RAVI\").json().get(\"support\") or []) if q[\"kind\"] == \"settings\"]:\n    ingest2(\"KEY-RAVI\", \"HW-RAVI\", support_results=[{\"id\": q[\"id\"], \"ok\": True, \"data\": sdata2}])\ns123 = admin.get(\"/machine/KEY-RAVI/support?tab=settings\").text\nrail123 = s123[s123.index('<nav class=\"srail\">'): s123.index(\"</nav>\", s123.index('<nav class=\"srail\">'))]\nnames123 = re.findall(r'<span class=\"nm\">([^<]*)</span>', rail123)\ns123v = admin.get(\"/machine/KEY-RAVI/support?tab=settings&s=VET_V1\").text\ncheck(\"TC-MONSRV-0123 the Settings tab has the app's rail on the left (the licensed strategies in the app's order, each with its \"\n      \"name, id · codename · mode and a mode dot) and ONE strategy's settings on the right: by default the first in rail order that is \"\n      \"not OFF, else ?s=<id>; the rail row of the shown strategy is marked; the header is the app's (id chip, name, sub, mode chip)\",\n      names123 == [\"Iron Condor V4\", \"TMA V2\", \"VET V1\"] and 'class=\"sr on\" style=\"--ac:#0ea5e9\" href=\"/machine/KEY-RAVI/support?tab=settings&s=IC_V4\"' in rail123\n      and \"IC_V4 · Icefield · PAPER\" in rail123 and '<span class=\"dot paper\"></span>' in rail123\n      and 'name=\"strategy\" value=\"IC_V4\"' in s123 and 'name=\"strategy\" value=\"VET_V1\"' not in s123\n      and 'name=\"strategy\" value=\"VET_V1\"' in s123v and 'name=\"strategy\" value=\"IC_V4\"' not in s123v\n      and '<span class=\"idchip\">VET_V1</span><b class=\"nm\">VET V1</b><span class=\"muted small\">NIFTY 5m trend · buy or sell, intraday or carry · Velvet</span>' in s123v\n      and '<span class=\"modechip paper\">PAPER</span>' in s123v, (names123, rail123[:300]))\nserver._ingest_hits.pop(\"KEY-RAVI\", None)\nadmin.post(\"/machine/KEY-RAVI/support/ask\", data={\"csrf\": sup_csrf, \"kind\": \"settings\"})\nsdata3 = dict(sdata2, strategies=dict(sdata2[\"strategies\"], VET_V1=dict(sdata2[\"strategies\"][\"VET_V1\"], trade_execution_mode=\"OFF\"),\n                                       TMA_V2=dict(sdata2[\"strategies\"][\"TMA_V2\"], trade_execution_mode=\"OFF\")))\nfor q in [q for q in (ingest2(\"KEY-RAVI\", \"HW-RAVI\").json().get(\"support\") or []) if q[\"kind\"] == \"settings\"]:\n    ingest2(\"KEY-RAVI\", \"HW-RAVI\", support_results=[{\"id\": q[\"id\"], \"ok\": True, \"data\": sdata3}])\ns124 = admin.get(\"/machine/KEY-RAVI/support?tab=settings\").text\ns124v = admin.get(\"/machine/KEY-RAVI/support?tab=settings&s=VET_V1\").text\nsv124 = admin.post(\"/machine/KEY-RAVI/support/save\", data={\"csrf\": sup_csrf, \"strategy\": \"VET_V1\", \"f.quantity.lots\": \"4\", \"t.quantity.lots\": \"int\"})\ncheck(\"TC-MONSRV-0124 two or more switched-off strategies fold into an Others group (n switched off) that opens when the shown \"\n      \"strategy is inside it, as the app's rail does; Save comes back to the same strategy\",\n      '<details class=\"others\" data-k=\"others\"><summary><span class=\"nm\">Others</span><span class=\"sub\">2 switched off</span>' in s124\n      and '<details class=\"others\" data-k=\"others\" open>' in s124v and '<span class=\"dot off\"></span>' in s124v\n      and sv124.status_code == 303 and sv124.headers[\"location\"].endswith(\"tab=settings&s=VET_V1\"), (sv124.status_code, sv124.headers.get(\"location\")))\n\n\nuv.should_exit = True\n",
   1
  ]
 ]
}

NEW_FILES = {}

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
