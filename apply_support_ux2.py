#!/usr/bin/env python3
# =====================================================================
#  apply_support_ux2.py  —  fence SUPPORT_UX2_20261215
#  (on top of SUPPORT_UX_20261215 / TD-221)
#
#  TD-222 (15 Dec 2026, Anbu's four points after trying the reworked Support pages on Dhivakar's VPS):
#   1. The Settings tab shows only the strategies the licence names (the app's own rule — its Settings
#      rail filters by entitlements.strategies; no list → everything). The other strategy files on the
#      machine are named in one small line.
#   2. "All settings" no longer folds while you read it: every folding section carries a key (data-k)
#      and the live refresh re-opens what was open after each render.
#   3. Settings are named as in the app: monitor_server/support_labels.py carries the labels of the
#      app's Settings page (generated from Settings.jsx by scripts/gen_support_labels.py), names for
#      the nested parts (legs, adjustments, spreads) and spells out the rest; the file key is shown
#      small under the name; yes/no shows as ON / OFF.
#   4. The Logs form's Day (and every drop-down in a kept form, the machine picker included) no longer
#      jumps back: a drop-down away from its default holds the live refresh, like a typed field.
#  Portal only; no app change. Tests TC-MONSRV-0114 … 0116.
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_support_ux2.py
#  Undo:                  python3 apply_support_ux2.py --rollback
#  After it:              monitor_server/deploy-monitor.command
# =====================================================================
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = "SUPPORT_UX2_20261215"
PARENT = "SUPPORT_UX_20261215"
PARENT_FILE = "monitor_server/pages.py"
SERVER_TESTS = ["monitor_server/test_monitor_server.py"]

SPANS = {
 "monitor_server/pages.py": [
  [
   "def _results_box(reqs, now: float, empty: str) -> str:\n",
   "def _day_options(now: float) -> str:\n",
   "def _results_box(reqs, now: float, empty: str) -> str:\n    \"\"\"The newest request in full; the earlier ones folded away, one line each (each keyed so a refresh keeps it open).\"\"\"\n    if not reqs:\n        return f'<div class=\"box\"><p class=\"empty\">{empty}</p></div>'\n    newest, older = reqs[0], reqs[1:]\n    out = f'<div class=\"box\">{_support_result(newest, now)}</div>'\n    if older:\n        items = \"\".join(f'<details class=\"hitem\" data-k=\"r:{e(str(r.get(\"id\")))}\"><summary>{_state_mark(r)} {e(r[\"summary\"])}<span class=\"muted\"> · '\n                        f'{hms(r.get(\"result_at\") or r[\"created\"])} IST · {e(r[\"by\"])}</span></summary>{_support_result(r, now)}</details>'\n                        for r in older)\n        out += f'<details class=\"hist\" data-k=\"hist\"><summary>Earlier requests ({len(older)})</summary>{items}</details>'\n    return out\n\n\n"
  ],
  [
   "def _settings_view(key: str, csrf: str, act: str, sreq: Optional[Dict[str, Any]], setres: Optional[Dict[str, Any]], now: float) -> str:\n",
   "def support_home(user, devs, latest: Dict[str, Any], now: float, badge: int = 0, partial: bool = False) -> str:\n",
   "def _settings_view(key: str, csrf: str, act: str, sreq: Optional[Dict[str, Any]], setres: Optional[Dict[str, Any]], now: float) -> str:\n    \"\"\"The Settings tab: the licensed strategies as cards, named as in the app, the allow-listed fields editable in place.\n    ── SUPPORT_UX2_20261215 ── only the strategies the licence names (the app's own rule), the app's field names,\n    and sections that stay open across the live refresh.\"\"\"\n    out = \"\"\n    if setres is not None:\n        out += f'<div class=\"box\">{_support_result(setres, now)}</div>'\n    if sreq is None:\n        return out + '<div class=\"box\"><p class=\"empty\">No settings read yet. Press Read settings.</p></div>'\n    if sreq.get(\"status\") == \"pending\":\n        return out + ('<div class=\"box\"><div class=\"rbox\"><div class=\"warnbox\">⏳ Reading the settings from the machine… '\n                      f'(asked {ago(sreq[\"created\"], now)}; it answers within 5–30 s)</div></div></div>')\n    res = sreq.get(\"result\") or {}\n    if sreq.get(\"status\") == \"expired\" or not res.get(\"ok\"):\n        return out + f'<div class=\"box\">{_support_result(sreq, now)}</div>'\n    d = res.get(\"data\") or {}\n    gc = d.get(\"global_config\") or {}\n    lots_paths = d.get(\"lots_paths\") or {}\n    modes = d.get(\"mode_values\") or [\"OFF\", \"PAPER\", \"LIVE\", \"PAPER_LIVE\"]\n    mode_key = d.get(\"mode_key\") or \"trade_execution_mode\"\n    ent = d.get(\"entitlements\") or {}\n    allowed = ent.get(\"strategies\") if isinstance(ent.get(\"strategies\"), list) else None   # no list → everything, as the app does\n    asof = f'as of {hms(sreq.get(\"result_at\"))} IST · v{e(d.get(\"version\") or \"?\")} · {e(d.get(\"ui_level\") or \"\")} user'\n    trade_on = gc.get(\"trade_on\")\n    flip = \"off\" if trade_on else \"on\"\n    out += (f'<div class=\"box\"><h4>GLOBAL <span class=\"muted\">{asof}</span></h4><div class=\"pad srow\">'\n            f'<div>Trading switch: <b class=\"{\"up\" if trade_on else \"bad\"}\">{\"ON\" if trade_on else \"OFF\"}</b>'\n            f' <span class=\"muted small\">(global trade_on — OFF stops every strategy from entering)</span></div>'\n            f'<form class=\"inline\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"set\">'\n            f'<input type=\"hidden\" name=\"path\" value=\"global.trade_on\"><input type=\"hidden\" name=\"value\" value=\"{flip}\">'\n            f'<button class=\"{\"danger\" if trade_on else \"btn\"}\">Turn {flip}</button></form>'\n            f'<form class=\"inline\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"settings\"><button class=\"btn\">Read again</button></form>'\n            '</div></div>')\n    hidden = []\n\n    def show(v: Any) -> str:\n        if isinstance(v, bool):\n            return \"ON\" if v else \"OFF\"\n        return _val(v)\n\n    for sid, cfg in (d.get(\"strategies\") or {}).items():\n        if not isinstance(cfg, dict):\n            continue\n        if allowed is not None and \"*\" not in allowed and sid not in allowed:\n            hidden.append(sid)\n            continue\n        name = _codename(sid)\n        mode = str(cfg.get(mode_key) or \"OFF\")\n        mopts = \"\".join(f'<option value=\"{e(m)}\"{\" selected\" if m == mode else \"\"}>{e(m)}</option>' for m in modes)\n        edit = (f'<form class=\"inline sfield keep\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"set\">'\n                f'<input type=\"hidden\" name=\"strategy\" value=\"{e(sid)}\"><input type=\"hidden\" name=\"path\" value=\"{e(mode_key)}\">'\n                f'<label>{e(support_labels.label(sid, mode_key))}<select name=\"value\">{mopts}</select></label>'\n                '<label class=\"chk\"><input type=\"checkbox\" name=\"confirm\" value=\"1\"> confirm (LIVE)</label><button class=\"p\">Change</button></form>')\n        for p in lots_paths.get(sid) or []:\n            cur = cfg\n            for part in p.split(\".\"):\n                cur = cur.get(part) if isinstance(cur, dict) else (cur[int(part)] if isinstance(cur, list) and part.isdigit() and int(part) < len(cur) else None)\n            edit += (f'<form class=\"inline sfield keep\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"set\">'\n                     f'<input type=\"hidden\" name=\"strategy\" value=\"{e(sid)}\"><input type=\"hidden\" name=\"path\" value=\"{e(p)}\">'\n                     f'<label>{e(support_labels.label(sid, p))}<input name=\"value\" type=\"number\" min=\"0\" max=\"1000\" value=\"{e(_val(cur)) if cur is not None else \"\"}\"></label>'\n                     '<button class=\"btn\">Change</button></form>')\n        rows = _flat(cfg)\n        trs = \"\".join(f'<tr><td>{e(support_labels.label(sid, k))}<div class=\"muted small\">{e(k)}</div></td><td>{e(show(v))}</td></tr>'\n                      for k, v in rows)\n        out += (f'<div class=\"box mt\"><h4>{e(sid)}{(\" · \" + e(name)) if name else \"\"} <span class=\"muted\">mode {e(mode)}</span></h4>'\n                f'<div class=\"pad\"><div class=\"sedit\">{edit}</div>'\n                f'<details class=\"hist\" data-k=\"all:{e(sid)}\"><summary>All settings ({len(rows)})</summary><div class=\"tbl\"><table>'\n                f'<tr><th>Setting <span class=\"muted\">(as named in the app · in the file)</span></th><th>Value</th></tr>{trs}</table></div></details></div></div>')\n    if hidden:\n        out += (f'<p class=\"muted small\">{len(hidden)} other strategy file{\"s\" if len(hidden) != 1 else \"\"} on the machine '\n                f'{\"are\" if len(hidden) != 1 else \"is\"} not in this licence and {\"are\" if len(hidden) != 1 else \"is\"} not shown: '\n                f'{e(\", \".join(sorted(hidden)))}.</p>')\n    extra = \"\"\n    if d.get(\"app_settings\"):\n        rows = _flat(d[\"app_settings\"])\n        extra += (f'<details class=\"hist\" data-k=\"app\"><summary>App settings ({len(rows)})</summary><div class=\"tbl\"><table>'\n                  + \"\".join(f'<tr><td>{e(humanize_app(k))}<div class=\"muted small\">{e(k)}</div></td><td>{e(show(v))}</td></tr>' for k, v in rows)\n                  + \"</table></div></details>\")\n    if ent:\n        extra += (f'<details class=\"hist\" data-k=\"ent\"><summary>Licence entitlements</summary><div class=\"tbl\"><table>'\n                  + \"\".join(f'<tr><td class=\"muted\">{e(k)}</td><td>{e(show(v))}</td></tr>' for k, v in _flat(ent)) + \"</table></div></details>\")\n    if extra:\n        out += f'<div class=\"box mt\"><h4>MACHINE</h4><div class=\"pad\">{extra}</div></div>'\n    out += ('<p class=\"muted small\">Lots are clamped to the licence cap on the machine (5 for standard users). A LIVE mode needs the '\n            'confirm box and a licence with live trading. Every change is audited, backed up on the machine, and shown to the user '\n            'in a banner naming you.</p>')\n    return out\n\n\ndef humanize_app(k: str) -> str:\n    return \" · \".join(support_labels.humanize(p) for p in str(k).split(\".\"))\n\n\n"
  ]
 ]
}

EDITS = {
 "monitor_server/pages.py": [
  [
   "from store import IST\n",
   "from store import IST\nimport support_labels   # ── SUPPORT_UX2_20261215 ──\n",
   1
  ],
  [
   "<form class=\"inline switch\" method=\"get\" action=\"/support/go\">",
   "<form class=\"inline switch keep\" method=\"get\" action=\"/support/go\">",
   1
  ],
  [
   "<details class=\"hist\"><summary>Change any allow-listed setting by path",
   "<details class=\"hist\" data-k=\"bypath\"><summary>Change any allow-listed setting by path",
   1
  ],
  [
   "if(k[j].checked!==k[j].defaultChecked)return true;}return false;}",
   "if(k[j].checked!==k[j].defaultChecked)return true;}\nvar s=m.querySelectorAll('.keep select');for(var q=0;q<s.length;q++){var dd=0;for(var o=0;o<s[q].options.length;o++){if(s[q].options[o].defaultSelected){dd=o;break;}}if(s[q].selectedIndex!==dd)return true;}/* SUPPORT_UX2_20261215: a drop-down away from its default is typing too */return false;}",
   1
  ],
  [
   "if(t!==m.getAttribute('data-h')){m.innerHTML=t;m.setAttribute('data-h',t);badge();tails();}",
   "if(t!==m.getAttribute('data-h')){var op=opened();m.innerHTML=t;m.setAttribute('data-h',t);reopen(op);badge();tails();}",
   1
  ],
  [
   "function tails(){",
   "function opened(){var r=[],ds=m.querySelectorAll('details[open][data-k]');for(var i=0;i<ds.length;i++)r.push(ds[i].getAttribute('data-k'));return r;}\nfunction reopen(op){for(var i=0;i<op.length;i++){var el=m.querySelector('details[data-k=\"'+op[i]+'\"]');if(el)el.open=true;}}/* SUPPORT_UX2_20261215: a refresh keeps every opened section open */\nfunction tails(){",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "\"entitlements\": {\"max_lots\": 5, \"live_trading\": False},\n",
   "\"entitlements\": {\"max_lots\": 5, \"live_trading\": False, \"strategies\": [\"VET_V1\", \"TMA_V2\"]},\n",
   1
  ],
  [
   "\"lots_paths\": {\"VET_V1\": [\"quantity.lots\"]},\n",
   "\"lots_paths\": {\"VET_V1\": [\"quantity.lots\"], \"TMA_V2\": [\"s1.main.lots\"]},\n",
   1
  ],
  [
   "\"strategies\": {\"VET_V1\": {\"trade_execution_mode\": \"PAPER\", \"quantity\": {\"lots\": 2}, \"exits\": {\"sl\": 100, \"tp\": 80}}}}\n",
   "\"strategies\": {\"VET_V1\": {\"trade_execution_mode\": \"PAPER\", \"quantity\": {\"lots\": 2}, \"exits\": {\"sl\": 100, \"tp\": 80}},\n                        \"TMA_V2\": {\"trade_execution_mode\": \"PAPER\", \"cut_neg_mtm_eod\": False, \"s1\": {\"main\": {\"lots\": 1}}},\n                        \"BB_V1\": {\"trade_execution_mode\": \"OFF\", \"lots\": 1}}}\n",
   1
  ],
  [
   "uv.should_exit = True\n",
   "# ── SUPPORT_UX2_20261215 (TD-222): licensed strategies only, the app's field names, sections that stay open, Day that stays ──\ns114 = admin.get(\"/machine/KEY-RAVI/support?tab=settings\").text\ncheck(\"TC-MONSRV-0114 the Settings tab shows only the strategies the licence names (the app's own rule: no list → all); the \"\n      \"other strategy files on the machine are named in one line, not shown as cards\",\n      \"VET_V1 · Velvet\" in s114 and \"TMA_V2 · Timberwolf\" in s114 and \"BB_V1 · Bobbin\" not in s114\n      and \"1 other strategy file on the machine is not in this licence and is not shown: BB_V1.\" in s114, None)\n\ncheck(\"TC-MONSRV-0115 settings are named as in the app's Settings page (cut_neg_mtm_eod → 'At EOD, Daily', s1.main.lots → \"\n      \"'Spread 1 · main leg · Lots'), a name the app has no label for is spelled out ('Exits · Stop loss'), the file key is \"\n      \"shown small under it, and a yes/no shows as ON / OFF; the table comes from scripts/gen_support_labels.py and is current\",\n      \"At EOD, Daily\" in s114 and \"Spread 1 · main leg · Lots\" in s114 and \"Exits · Stop loss\" in s114\n      and '<div class=\"muted small\">cut_neg_mtm_eod</div></td><td>OFF</td>' in s114\n      and _sp.run([sys.executable, os.path.join(HERE, \"..\", \"scripts\", \"gen_support_labels.py\"), \"--check\"],\n                  capture_output=True, text=True).returncode == 0, None)\n\njs116 = admin.get(re.search(r'src=\"(/static/app\\.js[^\"]*)\"', s114).group(1)).text\ncheck(\"TC-MONSRV-0116 the live refresh keeps every opened section open (details keyed by data-k, re-opened after each render) \"\n      \"and holds off while a drop-down (Day, Show, Lines, Mode, the machine picker) is away from its default — so 'All \"\n      \"settings' no longer folds while you read it and Day no longer jumps back to Today\",\n      'data-k=\"all:VET_V1\"' in s114 and 'class=\"inline sfield keep\"' in s114 and 'class=\"inline switch keep\"' in s114\n      and \"details[open][data-k]\" in js116 and \"el.open=true\" in js116 and \".keep select\" in js116\n      and \"defaultSelected\" in js116, None)\n\n\nuv.should_exit = True\n",
   1
  ]
 ]
}

NEW_FILES = {
 "monitor_server/support_labels.py": "\"\"\"── SUPPORT_UX2_20261215 ── (TD-222) Readable names for the settings the Support page shows.\n\nFIELD  — per strategy, the label the app's own Settings page shows for a config path (generated from\n         frontend/src/pages/Settings.jsx by scripts/gen_support_labels.py; refresh it after changing that page).\nGROUPS — names for the nested parts the app shows as tables or columns (legs, adjustments, spreads …).\nLEAF   — names for the common last parts (lots, premium_max, sl_pct …).\nlabel(sid, path) picks the first that fits and spells the rest out (cut_neg_mtm_eod → \"Cut neg MTM EOD\").\"\"\"\nfrom typing import Dict\n\nFIELD = {  # generated by scripts/gen_support_labels.py — do not edit by hand\n    \"BB_V1\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"session_start\": \"Session Start\",\n        \"session_end\": \"Session End\",\n        \"auto_square_off_time\": \"Auto Square-Off\",\n        \"sl_pct\": \"Stop Loss %\",\n        \"tp_pct\": \"Take Profit %\",\n        \"max_loss\": \"Max Loss (₹)\",\n        \"max_profit\": \"Max Profit (₹)\",\n        \"multiple_targets\": \"Enable\",\n        \"tp1_pct\": \"Target 1 %\",\n        \"tp2_pct\": \"Target 2 %\",\n        \"trailing_sl\": \"Trailing SL\",\n        \"max_premium\": \"Max Premium (₹)\",\n        \"max_trades_per_side\": \"Max Trades / Side\",\n        \"st_exit_gap\": \"Exit Gap\",\n    },\n    \"BB_V2\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"session_start\": \"Session Start\",\n        \"session_end\": \"Session End\",\n        \"auto_square_off_time\": \"Auto Square-Off\",\n        \"sl_pct\": \"Stop Loss %\",\n        \"tp_pct\": \"Take Profit %\",\n        \"max_premium\": \"Max Premium (₹)\",\n        \"max_trades_per_side\": \"Max Trades / Side\",\n        \"ce_lots\": \"CE Lots\",\n        \"pe_lots\": \"PE Lots\",\n        \"max_loss\": \"Max Loss (₹)\",\n        \"max_profit\": \"Max Profit (₹)\",\n    },\n    \"BRK_V1\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"quantity.lots\": \"Lots\",\n        \"dte_lot_mult\": \"DTE × lots (0 = skip day)\",\n        \"s2_enabled\": \"Enable 10:25 window\",\n        \"s2_only_if_flat\": \"Only if flat\",\n        \"s2_only_if_loss\": \"Only after a losing morning\",\n    },\n    \"HA_V1\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"trade_side_mode\": \"Trade Side\",\n        \"risk_reward_ratio\": \"Risk : Reward\",\n        \"target_override.enabled\": \"Fixed Target Override\",\n        \"target_override.points\": \"Target Points\",\n        \"min_sl_points\": \"Min SL (points)\",\n        \"max_trades_per_side\": \"Max Trades / Side\",\n        \"entry_conditions\": \"Entry Conditions\",\n        \"option_premium.min\": \"Minimum Premium\",\n        \"option_premium.max\": \"Maximum Premium\",\n        \"quantity.lots\": \"Number of Lots\",\n        \"max_loss\": \"Max Loss (₹)\",\n        \"max_profit\": \"Max Profit (₹)\",\n        \"session.primary.start\": \"Primary Session\",\n        \"session.secondary.enabled\": \"Secondary Session\",\n        \"session.secondary.start\": \"Secondary Times\",\n    },\n    \"IC_V1\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"entry_time\": \"Entry Time\",\n        \"exit_mode\": \"Exit Mode\",\n        \"next_open_time\": \"Next-Open Close\",\n        \"expiry_exit_time\": \"Expiry-Day Exit\",\n        \"hedge_close_when_flat\": \"Close Hedges When Flat\",\n        \"exit_time\": \"Exit Time\",\n        \"adjust_on_sl\": \"Adjust on Stop\",\n        \"adjust_delay_s\": \"Delay (s)\",\n        \"adjust_only\": \"ADJ-Only Execution\",\n        \"adjust_open_drop_pct\": \"Skip if NIFTY opens down (%)\",\n        \"second_condor.enabled\": \"Second condor\",\n        \"second_condor.delay_min\": \"Delay (min)\",\n        \"second_condor.cutoff\": \"Latest time\",\n        \"rsi_hold.enabled\": \"RSI hold\",\n        \"rsi_hold.rsi_level\": \"RSI level\",\n        \"rsi_hold.backstop_pct\": \"Backstop (% over entry)\",\n        \"rsi_hold.from_time\": \"Hold from\",\n        \"rsi_hold.restore\": \"Restore stop\",\n        \"quantity.lot_size\": \"Lot Size\",\n        \"freeze_qty\": \"Freeze Qty\",\n        \"margin_guard\": \"Margin Guard\",\n        \"allow_strangle_degrade\": \"Allow Strangle Degrade\",\n        \"entry_late_grace_s\": \"Late-Entry Grace (s)\",\n        \"gtt_limit_buffer_pct\": \"GTT Limit Buffer %\",\n    },\n    \"IC_V2\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"entry_time\": \"Entry Time\",\n        \"exit_mode\": \"Exit Mode\",\n        \"next_open_time\": \"Next-Open Close\",\n        \"expiry_exit_time\": \"Expiry-Day Exit\",\n        \"hedge_close_when_flat\": \"Close Hedges When Flat\",\n        \"exit_time\": \"Exit Time\",\n        \"adjust_on_sl\": \"Adjust on Stop\",\n        \"adjust_delay_s\": \"Delay (s)\",\n        \"adjust_only\": \"ADJ-Only Execution\",\n        \"adjust_open_drop_pct\": \"Skip if NIFTY opens down (%)\",\n        \"second_condor.enabled\": \"Second condor\",\n        \"second_condor.delay_min\": \"Delay (min)\",\n        \"second_condor.cutoff\": \"Latest time\",\n        \"rsi_hold.enabled\": \"RSI hold\",\n        \"rsi_hold.rsi_level\": \"RSI level\",\n        \"rsi_hold.backstop_pct\": \"Backstop (% over entry)\",\n        \"rsi_hold.from_time\": \"Hold from\",\n        \"rsi_hold.restore\": \"Restore stop\",\n        \"quantity.lot_size\": \"Lot Size\",\n        \"freeze_qty\": \"Freeze Qty\",\n        \"margin_guard\": \"Margin Guard\",\n        \"allow_strangle_degrade\": \"Allow Strangle Degrade\",\n        \"entry_late_grace_s\": \"Late-Entry Grace (s)\",\n        \"gtt_limit_buffer_pct\": \"GTT Limit Buffer %\",\n    },\n    \"IC_V4\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"entry_time\": \"Entry Time\",\n        \"exit_mode\": \"Exit Mode\",\n        \"next_open_time\": \"Next-Open Close\",\n        \"expiry_exit_time\": \"Expiry-Day Exit\",\n        \"hedge_close_when_flat\": \"Close Hedges When Flat\",\n        \"exit_time\": \"Exit Time\",\n        \"adjust_on_sl\": \"Adjust on Stop\",\n        \"adjust_delay_s\": \"Delay (s)\",\n        \"adjust_only\": \"ADJ-Only Execution\",\n        \"adjust_open_drop_pct\": \"Skip if NIFTY opens down (%)\",\n        \"second_condor.enabled\": \"Second condor\",\n        \"second_condor.delay_min\": \"Delay (min)\",\n        \"second_condor.cutoff\": \"Latest time\",\n        \"rsi_hold.enabled\": \"RSI hold\",\n        \"rsi_hold.rsi_level\": \"RSI level\",\n        \"rsi_hold.backstop_pct\": \"Backstop (% over entry)\",\n        \"rsi_hold.from_time\": \"Hold from\",\n        \"rsi_hold.restore\": \"Restore stop\",\n        \"quantity.lot_size\": \"Lot Size\",\n        \"freeze_qty\": \"Freeze Qty\",\n        \"margin_guard\": \"Margin Guard\",\n        \"allow_strangle_degrade\": \"Allow Strangle Degrade\",\n        \"entry_late_grace_s\": \"Late-Entry Grace (s)\",\n        \"gtt_limit_buffer_pct\": \"GTT Limit Buffer %\",\n    },\n    \"SCALP_V3\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"trade_side_mode\": \"Trade Side\",\n        \"min_sl_points\": \"Risk Min SL\",\n        \"risk_max_sl_points\": \"Risk Max SL\",\n        \"max_sl_points\": \"Max SL Cap\",\n        \"hedge_sl_points\": \"Hedge SL Points\",\n        \"risk_reward_ratio\": \"Risk / Reward\",\n        \"option_premium.min\": \"Minimum Premium\",\n        \"option_premium.max\": \"Maximum Premium\",\n        \"max_loss\": \"Max Loss (₹)\",\n        \"max_profit\": \"Max Profit (₹)\",\n        \"quantity.lots\": \"Number of Lots\",\n        \"session.primary.start\": \"Primary Session\",\n        \"session.secondary.enabled\": \"Secondary Session\",\n        \"session.secondary.start\": \"Secondary Times\",\n    },\n    \"SCALP_V5\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"trade_side_mode\": \"Trade Side\",\n        \"sl_points\": \"Stop Loss (points)\",\n        \"tp_points\": \"Take Profit (points)\",\n        \"option_premium.min\": \"Minimum Premium\",\n        \"option_premium.max\": \"Maximum Premium\",\n        \"max_loss\": \"Max Loss (₹)\",\n        \"max_profit\": \"Max Profit (₹)\",\n        \"quantity.lots\": \"Number of Lots\",\n        \"session.primary.start\": \"Primary Session\",\n        \"session.secondary.enabled\": \"Secondary Session\",\n        \"session.secondary.start\": \"Secondary Times\",\n        \"eod_squareoff_time\": \"EOD Square-off\",\n    },\n    \"TMA_V1\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"trade_mode\": \"Trade Mode\",\n        \"session_start\": \"Entry Window\",\n        \"exit_time\": \"Exit Time\",\n        \"c1.max_trades_per_day\": \"Max Trades/Day\",\n        \"quantity.lot_size\": \"Lot Size\",\n        \"margin_guard\": \"Margin Guard\",\n        \"wing_mode\": \"Hedge Fallback\",\n        \"cut_neg_mtm_eod\": \"At EOD, Daily\",\n    },\n    \"TMA_V2\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"trade_mode\": \"Trade Mode\",\n        \"session_start\": \"Entry Window\",\n        \"exit_time\": \"Exit Time\",\n        \"s1.max_trades_per_day\": \"Max Trades/Day\",\n        \"max_extension_pct\": \"Max Extension %\",\n        \"trend_rules.enabled\": \"Trend rules (Dec 2026 study)\",\n        \"weekend_kicker.enabled\": \"Weekend kicker (Friday → next trading day)\",\n        \"quantity.lot_size\": \"Lot Size\",\n        \"margin_guard\": \"Margin Guard\",\n        \"wing_mode\": \"Hedge Fallback\",\n        \"cut_neg_mtm_eod\": \"At EOD, Daily\",\n    },\n    \"TSG_V1\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"entry_time\": \"Entry Time\",\n        \"exit_time\": \"Exit (EOD) Time\",\n        \"lots\": \"Lots\",\n        \"expiry_lots\": \"Expiry-Day Lots\",\n        \"mtm_sl_per_lot\": \"MTM SL ₹ per lot\",\n        \"mtm_sl_hard_mult\": \"Hard stop × SL\",\n        \"mtm_target\": \"MTM Target ₹\",\n        \"iv_sl_delta_pts\": \"IV SL Δ pts\",\n        \"iv_sl_pct\": \"IV SL % (absolute)\",\n        \"min_entry_iv\": \"Min Entry IV (0 = off)\",\n    },\n    \"VET_V1\": {\n        \"trade_execution_mode\": \"Mode\",\n        \"leg_action\": \"Leg Action\",\n        \"eod_square\": \"Trade Style\",\n        \"entry_cutoff\": \"Entry Cutoff\",\n        \"exit_time\": \"Exit Time\",\n        \"quantity.lots\": \"Lots\",\n        \"dte_lot_mult\": \"DTE × lots (0 = skip day)\",\n        \"max_trades_per_day\": \"Max Trades/Day\",\n        \"trend_len\": \"Trend Length\",\n        \"flip_guard_enabled\": \"Opening flip guard\",\n        \"atm_offset\": \"ATM Offset (strikes)\",\n        \"atm_offset_by_dte\": \"ATM offset by days to expiry\",\n        \"sl_pct\": \"SL % of entry premium (0 = off)\",\n        \"tp_pct\": \"TP % of entry premium (0 = off)\",\n    },\n}  # end FIELD\n\nGROUPS: Dict[str, str] = {\n    \"quantity\": \"Quantity\", \"session\": \"Session\", \"session.primary\": \"Session · primary\",\n    \"session.secondary\": \"Session · secondary\", \"option_premium\": \"Option premium\", \"target_override\": \"Target override\",\n    \"adjust\": \"Adjustments\", \"adjust.L1\": \"Adjustment L1\", \"adjust.L2\": \"Adjustment L2\",\n    \"legs\": \"Legs\", \"legs.0\": \"Leg 1\", \"legs.1\": \"Leg 2\", \"legs.2\": \"Leg 3\", \"legs.3\": \"Leg 4\",\n    \"s1\": \"Spread 1\", \"s1.main\": \"Spread 1 · main leg\", \"s1.hedge\": \"Spread 1 · hedge leg\",\n    \"c1\": \"Leg 1\", \"c1.sell\": \"Leg 1 · sell\", \"c1.buy\": \"Leg 1 · buy\",\n    \"trend_rules\": \"Trend rules\", \"second_condor\": \"Second condor\", \"weekend_kicker\": \"Weekend kicker\",\n    \"atm_offset_by_dte\": \"ATM offset by days to expiry\", \"sma\": \"SMA\", \"supertrend\": \"Supertrend\", \"exits\": \"Exits\",\n}\n\nLEAF: Dict[str, str] = {\n    \"lots\": \"Lots\", \"ce_lots\": \"CE lots\", \"pe_lots\": \"PE lots\", \"expiry_lots\": \"Expiry-day lots\",\n    \"lots_leg1\": \"Lots · leg 1\", \"lots_leg2\": \"Lots · leg 2\", \"leg1_lots\": \"Leg 1 lots\", \"leg2_lots\": \"Leg 2 lots\",\n    \"lot_size\": \"Lot size\", \"underlying\": \"Underlying\", \"premium_max\": \"Max premium\", \"premium_min\": \"Min premium\",\n    \"hedge_premium_max\": \"Hedge max premium\", \"hedge_max_premium\": \"Hedge max premium\", \"hedge_enabled\": \"Hedge\",\n    \"sl_pct\": \"Stop loss %\", \"tp_pct\": \"Target %\", \"sl_unit\": \"Stop-loss unit\", \"tp_unit\": \"Target unit\",\n    \"sl_val\": \"Stop loss\", \"tp_val\": \"Target\", \"sl_mode\": \"Stop-loss mode\", \"tp_mode\": \"Target mode\",\n    \"sl_pts\": \"Stop loss (points)\", \"tp_pts\": \"Target (points)\", \"sl\": \"Stop loss\", \"tp\": \"Target\",\n    \"trail_arm\": \"Trail arms at\", \"trail_pct\": \"Trail %\", \"cap\": \"Cap\", \"enabled\": \"Enabled\",\n    \"entry_time\": \"Entry time\", \"exit_time\": \"Exit time\", \"entry_cutoff_time\": \"Entry cut-off\", \"cutoff\": \"Cut-off\",\n    \"check_at\": \"Check at\", \"session_start\": \"Session start\", \"session_end\": \"Session end\", \"start\": \"Start\", \"end\": \"End\",\n    \"max_trades_per_day\": \"Max trades per day\", \"trade_execution_mode\": \"Mode\", \"trade_mode\": \"Trade mode\",\n    \"trade_side_mode\": \"Trade side\", \"signal_tf\": \"Signal timeframe\", \"timeframe\": \"Timeframe\", \"tf\": \"Timeframe\",\n    \"period\": \"Period\", \"mult\": \"Multiplier\", \"max_loss\": \"Max loss\", \"max_profit\": \"Max profit\", \"min\": \"Min\", \"max\": \"Max\",\n    \"points\": \"Points\", \"eod_square\": \"Square off at EOD\", \"skip_expiry_day\": \"Skip expiry day\", \"wing_max\": \"Max wing price\",\n    \"pct\": \"%\", \"mtm_sl\": \"MTM stop loss\", \"cut_neg_mtm_eod\": \"At EOD, daily: cut losers\",\n}\n\n_ABBR = {\"sl\": \"SL\", \"tp\": \"target\", \"pct\": \"%\", \"mtm\": \"MTM\", \"eod\": \"EOD\", \"dte\": \"DTE\", \"atm\": \"ATM\", \"ce\": \"CE\",\n         \"pe\": \"PE\", \"ema\": \"EMA\", \"sma\": \"SMA\", \"tf\": \"timeframe\", \"pts\": \"points\", \"orb\": \"ORB\", \"gtt\": \"GTT\", \"id\": \"ID\"}\n\n\ndef humanize(key: str) -> str:\n    \"\"\"ema_fast1 → \"EMA fast1\"; cut_neg_mtm_eod → \"Cut neg MTM EOD\".\"\"\"\n    words = [(_ABBR.get(w.lower(), w)) for w in str(key).split(\"_\") if w]\n    if not words:\n        return str(key)\n    if words[0] not in _ABBR.values():\n        words[0] = words[0][:1].upper() + words[0][1:]\n    return \" \".join(words)\n\n\ndef label(sid: str, path: str) -> str:\n    \"\"\"The name the user knows a setting by: the app's label when it has one, else group · leaf spelled out.\"\"\"\n    f = FIELD.get(str(sid or \"\").upper(), {})\n    if path in f:\n        return f[path]\n    parts = str(path).split(\".\")\n    leaf, prefix = parts[-1], \".\".join(parts[:-1])\n    leaf_l = f.get(leaf) or LEAF.get(leaf) or humanize(leaf)\n    if not prefix:\n        return leaf_l\n    group = GROUPS.get(prefix) or f.get(prefix) or \" · \".join(GROUPS.get(p) or humanize(p) for p in parts[:-1])\n    return f\"{group} · {leaf_l}\"\n",
 "scripts/gen_support_labels.py": "#!/usr/bin/env python3\n\"\"\"── SUPPORT_UX2_20261215 ── Regenerate monitor_server/support_labels.py's FIELD table from the app's Settings page.\n\nEvery `<Field label=\"…\">` in frontend/src/pages/Settings.jsx whose control calls an updater with a config path\n(`updateTMA([\"cut_neg_mtm_eod\"], …)`, `updateORB(\"lots\", …)`) gives that path the label the user sees in the app.\nRun after changing the Settings page:  python3 scripts/gen_support_labels.py   (--check: exit 1 when stale)\n\"\"\"\nimport json\nimport re\nimport sys\nfrom pathlib import Path\n\nROOT = Path(__file__).resolve().parent.parent\nSRC = ROOT / \"frontend\" / \"src\" / \"pages\" / \"Settings.jsx\"\nDEST = ROOT / \"monitor_server\" / \"support_labels.py\"\nMARK_A = \"FIELD = {  # generated by scripts/gen_support_labels.py — do not edit by hand\\n\"\nMARK_B = \"}  # end FIELD\\n\"\n\n\ndef extract(src: str):\n    start = src.index('      case \"BB_V1\":')\n    end = src.index(\"\\n  };\", start)\n    body = src[start:end]\n    head = body[: body.index(\"\\n\") + 1]\n    chunks = re.split(r'\\n(\\s*case \"[A-Z0-9_]+\":(?:\\s*case \"[A-Z0-9_]+\":)*)', body[len(head):])\n    blocks = [(re.findall(r'case \"([A-Z0-9_]+)\"', head), chunks[0])]\n    for i in range(1, len(chunks), 2):\n        blocks.append((re.findall(r'case \"([A-Z0-9_]+)\"', chunks[i]), chunks[i + 1]))\n    field_re = re.compile(r'<Field\\s+label=(?:\"([^\"]*)\"|\\{`([^`]*)`\\}|\\{\"([^\"]*)\"\\})')\n    call_re = re.compile(r'update[A-Za-z0-9]*\\(\\s*(?:[a-zA-Z]+,\\s*)?(?:\\[((?:\"[^\"]+\"\\s*,?\\s*)+)\\]|\"([a-zA-Z0-9_]+)\")')\n    out = {}\n    for cases, blk in blocks:\n        fields = list(field_re.finditer(blk))\n        m = {}\n        for i, f in enumerate(fields):\n            label = f.group(1) or f.group(2) or f.group(3)\n            seg = blk[f.end(): fields[i + 1].start() if i + 1 < len(fields) else len(blk)]\n            c = call_re.search(seg)\n            if not c:\n                continue\n            path = \".\".join(re.findall(r'\"([^\"]+)\"', c.group(1))) if c.group(1) else c.group(2)\n            m.setdefault(path, label)\n        for sid in cases:\n            if sid != \"APP\" and m:\n                out[sid] = dict(m)\n    return out\n\n\ndef render(table) -> str:\n    lines = [MARK_A]\n    for sid in sorted(table):\n        lines.append(f\"    {json.dumps(sid)}: {{\\n\")\n        for p, lab in table[sid].items():\n            lines.append(f\"        {json.dumps(p)}: {json.dumps(lab, ensure_ascii=False)},\\n\")\n        lines.append(\"    },\\n\")\n    lines.append(MARK_B)\n    return \"\".join(lines)\n\n\ndef main():\n    cur = DEST.read_text(encoding=\"utf-8\")\n    a, b = cur.index(MARK_A), cur.index(MARK_B) + len(MARK_B)\n    new = cur[:a] + render(extract(SRC.read_text(encoding=\"utf-8\"))) + cur[b:]\n    if \"--check\" in sys.argv:\n        if new != cur:\n            print(\"monitor_server/support_labels.py is stale — run python3 scripts/gen_support_labels.py\")\n            sys.exit(1)\n        print(\"support_labels.py up to date\")\n        return\n    if new != cur:\n        DEST.write_text(new, encoding=\"utf-8\")\n        print(\"support_labels.py refreshed\")\n    else:\n        print(\"support_labels.py unchanged\")\n\n\nif __name__ == \"__main__\":\n    main()\n"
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
if not os.path.isdir(os.path.join(repo, "monitor_server")):
    die(f"{repo} is not the scalp-app repo (no monitor_server) — pass --repo PATH")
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


TARGETS = sorted(set(EDITS) | set(SPANS))

if "--rollback" in args:
    n = 0
    for rel in TARGETS:
        if os.path.exists(bak(rel)):
            shutil.move(bak(rel), rp(rel))
            n += 1
    for rel in NEW_FILES:
        if os.path.exists(rp(rel)):
            os.remove(rp(rel))
            n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

if PARENT not in read(PARENT_FILE):
    die(f"parent fence {PARENT} not found in {PARENT_FILE} — apply apply_support_ux.py first")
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
    say(f"  ✓ {rel}")
for rel, content in NEW_FILES.items():
    write(rel, content)
    if rel.startswith("scripts/"):
        os.chmod(rp(rel), 0o755)
    say(f"  ✓ {rel} (new)")

if "--skip-tests" not in args:
    home = tempfile.mkdtemp(prefix="apply_support_ux2_home_")
    env = dict(os.environ, HOME=home, USERPROFILE=home, SCALP_TEST_MODE="1", TMPDIR=home)
    failed = []
    for t in SERVER_TESTS:
        say(f"  test {t}")
        r = subprocess.run([sys.executable, os.path.basename(t)], cwd=rp(os.path.dirname(t)), env=env,
                           capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            failed.append(t)
            say(r.stdout[-4000:] + r.stderr[-2000:])
    shutil.rmtree(home, ignore_errors=True)
    if failed:
        die("tests failed: " + ", ".join(failed) + "  (files are patched; --rollback undoes)")
    say("tests passed")

say(f"\n✓ {FENCE} applied.  Deploy the portal: cd monitor_server && ./deploy-monitor.command")
