#!/usr/bin/env python3
# apply_fleet_widget.py — fence FLEET_WIDGET_20261223 (TD-330)
# 23 Dec 2026: the fleet on the iPhone Home Screen. The widget (monitor_server/widget/ScalpFleet.js, for the Scriptable app)
# asks the Fleet Monitor itself, so it works with the Mac off and without Tailscale. For that the Fleet Monitor gets:
#   1. a third kind of key on Support -> Actions, "phone widget (fleet summary only)" (support.py, server.py, pages.py). It
#      starts with swt_, so every other address refuses it, also after a rollback;
#   2. GET /api/v1/widget: the Fleet page's own numbers cut down to what the widget draws, with no licence key, account name
#      or leg (server.py, app_fleet.py). Reading only.
# No change to the app, no release. Live after monitor_server/deploy-monitor.command.
# Tests: monitor_server/test_fleet_widget.py TC-WIDGET-0001..0005, monitor_server/widget/test_scalp_fleet.mjs TC-WIDGET-0006..0015.
# Run: python3 apply_fleet_widget.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "FLEET_WIDGET_20261223"
PARENTS = {"monitor_server/support.py": "REMOTE_UPDATE_20261216", "monitor_server/app_fleet.py": "FLEET_STRAT_ONE_20261221",
           "monitor_server/server.py": "FLEET_STRAT_DETAIL_20261221", "monitor_server/pages.py": "IC_TRAIL_VIEW_20261222"}
BUILD = {}   # the Fleet Monitor runs on the droplet: no desktop build copy
args = sys.argv[1:]
USAGE = "usage: python3 apply_fleet_widget.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["monitor_server/test_fleet_widget.py", "monitor_server/widget/test_scalp_fleet.mjs", "monitor_server/test_debug_link.py",
         "monitor_server/test_support_token_page.py", "monitor_server/test_app_fleet.py"]
EDITS = {'monitor_server/support.py': [('TOKEN_PREFIX = "sst_"\n',
                                'TOKEN_PREFIX = "sst_"\n'
                                "# ── FLEET_WIDGET_20261223 ── the iPhone widget's key: reads GET /api/v1/widget and nothing else. Its own prefix, so every\n"
                                '# other door (check_token below, and the code before this change) refuses it\n'
                                'WIDGET_PREFIX = "swt_"\n'
                                'SCOPES = ("full", "read", "widget")\n'),
                               ('    tok = TOKEN_PREFIX + secrets.token_urlsafe(32)\n',
                                '    tok = (WIDGET_PREFIX if scope == "widget" else TOKEN_PREFIX) + secrets.token_urlsafe(32)   # ── FLEET_WIDGET_20261223 ──\n'),
                               ('                  (_th(tok), username, str(label or "")[:60], now, "read" if scope == "read" else "full"))\n',
                                '                  (_th(tok), username, str(label or "")[:60], now, scope if scope in SCOPES else "full"))\n'),
                               ('def check_token(token: Optional[str], now: Optional[float] = None) -> Optional[Dict[str, Any]]:\n',
                                'def check_token(token: Optional[str], now: Optional[float] = None, prefix: str = TOKEN_PREFIX) -> Optional[Dict[str, Any]]:\n'),
                               ('    if not token or not str(token).startswith(TOKEN_PREFIX) or len(token) > 120:\n',
                                '    if not token or not str(token).startswith(prefix) or len(token) > 120:\n'),
                               ('            "scope": "read" if r["scope"] == "read" else "full"}   # ── DEBUG_LINK_20261215 ──\n',
                                '            "scope": r["scope"] if r["scope"] in SCOPES else "full"}   # ── DEBUG_LINK_20261215 ──\n'),
                               ('             "scope": "read" if r["scope"] == "read" else "full"}\n',
                                '             "scope": r["scope"] if r["scope"] in SCOPES else "full"}\n')],
 'monitor_server/app_fleet.py': [('  POST /api/v1/app/logout   ends that session\n',
                                  '  POST /api/v1/app/logout   ends that session\n'
                                  '  GET  /api/v1/widget       → widget(facts()) for the iPhone widget, by its own key   ── FLEET_WIDGET_20261223 ──\n'),
                                 ('        "feed": feed_rows,\n',
                                  '        "feed": feed_rows,\n'
                                  '    }\n'
                                  '\n'
                                  '\n'
                                  '# ── FLEET_WIDGET_20261223 ── (TD-330) ────────────────────────────────────────────────────────────────────────────────\n'
                                  'def widget(f: Dict[str, Any]) -> Dict[str, Any]:\n'
                                  '    """facts() cut down to what the iPhone widget draws, field by field: no licence key, leg, price or account name."""\n'
                                  '    t = f["totals"]\n'
                                  '    legs: Dict[str, int] = {}\n'
                                  '    for m in f["machines"]:\n'
                                  '        for s in m["strategies"]:\n'
                                  '            legs[s["name"]] = legs.get(s["name"], 0) + s["open_legs"]\n'
                                  '    return {\n'
                                  '        "ok": True, "now": f["now"], "day": f["day"],\n'
                                  '        "totals": {k: t[k] for k in ("mtm", "realised", "unrealised", "open_legs", "online", "machines")},\n'
                                  '        "series": f["fleet_series"],\n'
                                  '        "attention": [{"machine": a["machine"], "text": a["text"][:140]} for a in f["attention"][:3]],\n'
                                  '        "attention_count": len(f["attention"]) + f["attention_more"],\n'
                                  '        "machines": [{"label": m["label"], "status": m["status"], "status_text": m["status_text"], "last_seen": m["last_seen"],\n'
                                  '                      "kite": (m["kite"] or {}).get("state"), "mtm": m["mtm"], "open_legs": m["open_legs"],\n'
                                  '                      "problem": m["problem"]} for m in f["machines"]],\n'
                                  '        "strategies": [{"name": s["name"], "mtm": s["mtm"], "open_legs": legs.get(s["name"], 0)} for s in f["strategies"]],\n')],
 'monitor_server/server.py': [('        store.audit(u["username"], "logout", "the Fleet page in the Scalp app", client_ip(request))\n    return {"ok": True}\n\n',
                               '        store.audit(u["username"], "logout", "the Fleet page in the Scalp app", client_ip(request))\n'
                               '    return {"ok": True}\n'
                               '\n'
                               '\n'
                               '# ── FLEET_WIDGET_20261223 ── (TD-330) the fleet on the iPhone Home Screen (tools/phone_widget/ScalpFleet.js). The widget has\n'
                               '# no sign-in: it sends a "phone widget" key made on Support → Actions, which opens this address only, for reading.\n'
                               '@app.get("/api/v1/widget")\n'
                               'def widget_data(request: Request):\n'
                               '    t = support.check_token(app_fleet.bearer(request.headers), prefix=support.WIDGET_PREFIX)\n'
                               '    u = auth.get_user(t["username"]) if t else None\n'
                               '    if not u or u["disabled"]:\n'
                               '        return JSONResponse({"ok": False, "error": "a valid phone widget key is required"}, status_code=401)\n'
                               '    now = time.time()\n'
                               '    if not _rate_ok("tok:" + t["token_hash"], now):\n'
                               '        return JSONResponse({"ok": False, "error": "too many requests"}, status_code=429)\n'
                               '    today = pages.now_ist_day(now)\n'
                               '    return app_fleet.widget(app_fleet.facts(\n'
                               '        u, store.devices(), store.snapshots(), store.unacked_counts(now - 7 * 86400), now, today,\n'
                               '        attention=store.alerts(None, True, now - 7 * 86400, limit=50), series=store.mtm_series(today)))\n'
                               '\n'),
                              ('        scope = "read" if f.get("scope") == "read" else "full"   # ── DEBUG_LINK_20261215 ──\n',
                               '        scope = f.get("scope") if f.get("scope") in support.SCOPES else "full"   # ── DEBUG_LINK_20261215 / FLEET_WIDGET_20261223 ──\n'),
                              ('        store.audit(u["username"], "support_token_new", f"{f.get(\'label\', \'\')[:60]} ({\'read only\' if scope == \'read\' else '
                               '\'full\'})", client_ip(request))\n',
                               '        store.audit(u["username"], "support_token_new", f"{f.get(\'label\', \'\')[:60]} ({ {\'read\': \'read only\', \'widget\': \'phone '
                               'widget\'}.get(scope, \'full\') })", client_ip(request))\n')],
 'monitor_server/pages.py': [('                  + \'</div><span class="muted">On your Mac: <code>scalp-support token save \' + e(new_token) + '
                              "'</code></span></div>')\n",
                              '                  + \'</div><span class="muted">\' + ("Paste it into Scalp Fleet in Scriptable on your iPhone."   # ── '
                              'FLEET_WIDGET_20261223 ──\n'
                              '                  if new_token.startswith("swt_") else\n'
                              '                  "On your Mac: <code>scalp-support token save " + e(new_token) + "</code>") + \'</span></div>\')\n'),
                             ('        trs = "".join(f\'<tr><td>{e(t.get("label") or "(no label)")}</td><td>{"read only" if t.get("scope") == "read" else "read and '
                              'change"}</td>\'   # ── DEBUG_LINK_20261215 ──\n',
                              '        trs = "".join(f\'<tr><td>{e(t.get("label") or "(no label)")}</td><td>{ {"read": "read only", "widget": "phone '
                              'widget"}.get(t.get("scope"), "read and change") }</td>\'   # ── DEBUG_LINK_20261215 / FLEET_WIDGET_20261223 ──\n'),
                             ('                 \'<option value="read">read only (cloud Claude sessions)</option></select></label><button class="btn">New '
                              "token</button></form>'\n",
                              '                 \'<option value="read">read only (cloud Claude sessions)</option>\'\n'
                              '                 \'<option value="widget">phone widget (fleet summary only)</option></select></label><button class="btn">New '
                              "token</button></form>'\n"),
                             ('                 \'give that one to the cloud environment the "Debug with Claude" link opens.</p></div></div>\')\n',
                              '                 \'give that one to the cloud environment the "Debug with Claude" link opens. \'\n'
                              "                 'A phone widget key shows the fleet summary on your iPhone and opens nothing else.</p></div></div>')\n")]}
NEW = {'monitor_server/widget/ScalpFleet.js': '// Variables used by Scriptable.\n'
                                        '// These must be at the very top of the file. Do not edit.\n'
                                        '// icon-color: deep-purple; icon-glyph: satellite-dish;\n'
                                        '// Scalp Fleet: the Fleet Monitor on the iPhone Home Screen, for the Scriptable app.  -- FLEET_WIDGET_20261223 -- (TD-330)\n'
                                        '// Read-only. It asks the Fleet Monitor itself, so it works with the Mac off and without Tailscale. It cannot trade.\n'
                                        '// First run: open it in Scriptable and paste a "phone widget" key (Fleet Monitor -> a machine -> Support -> Actions).\n'
                                        "// The key stays in the iPhone's Keychain, never in this file.\n"
                                        'const PORTAL = "https://139-59-8-202.sslip.io";\n'
                                        'const KEY = "scalp_fleet_key";\n'
                                        'const C = { bg: "#120C26", text: "#FFFFFF", muted: "#AFA9CC", up: "#4ADE80", down: "#FF7B8A", warn: "#FBBF24", rule: "#4A4368" '
                                        '};\n'
                                        'const fm = FileManager.local();\n'
                                        'const CACHE = fm.joinPath(fm.documentsDirectory(), "scalp_fleet.json");\n'
                                        '\n'
                                        'const ist = s => new Date((s + 19800) * 1000).toISOString();\n'
                                        'const istDay = s => ist(s).slice(0, 10);\n'
                                        'const istTime = s => ist(s).slice(11, 16);\n'
                                        'const plural = (n, one) => n + " " + one + (n === 1 ? "" : "s");\n'
                                        '\n'
                                        "// The Fleet page's rounding (fleetKit.inr): .50 goes to the even rupee, so both show the same figure.\n"
                                        'function round(n) {\n'
                                        '  const f = Math.floor(n), d = n - f;\n'
                                        '  return d > 0.5 || (d === 0.5 && f % 2 !== 0) ? f + 1 : f;\n'
                                        '}\n'
                                        'const tone = n => (round(n) > 0 ? C.up : round(n) < 0 ? C.down : C.text);\n'
                                        'function rupees(n) {\n'
                                        '  const r = round(n);\n'
                                        '  return (r > 0 ? "+" : r < 0 ? "\\u2212" : "") + "\\u20B9" + Math.abs(r).toLocaleString("en-IN");\n'
                                        '}\n'
                                        '\n'
                                        '// ---- what to show -------------------------------------------------------------------------------------------------\n'
                                        'function machineRow(m) {\n'
                                        '  const late = m.status !== "ok";\n'
                                        '  const kite = m.kite === "out" ? "Kite logged out" : m.kite === "off" ? "Kite trading off" : "";\n'
                                        '  return { mark: late ? "\\u25CB" : "\\u25CF", markColor: late || kite ? C.warn : C.up, name: m.label, value: m.mtm,\n'
                                        '           sub: late ? m.status_text : kite || (m.open_legs ? plural(m.open_legs, "leg") : ""), warn: late || !!kite };\n'
                                        '}\n'
                                        'const strategyRow = s => ({ name: s.name, value: s.mtm, sub: s.open_legs ? plural(s.open_legs, "leg") : "", warn: false });\n'
                                        '\n'
                                        '// One machine: its strategies. Several: the machines, then (large) the strategies of the whole fleet.\n'
                                        'function rows(d, family) {\n'
                                        '  const strategies = d.strategies.map(strategyRow);\n'
                                        '  if (d.machines.length < 2) {\n'
                                        '    const trouble = d.machines.map(machineRow).filter(r => r.warn);\n'
                                        '    return [...trouble, ...strategies];\n'
                                        '  }\n'
                                        '  const machines = d.machines.map(machineRow);\n'
                                        '  return family === "large" ? [...machines, ...strategies] : machines;\n'
                                        '}\n'
                                        '\n'
                                        'function view(d, problem, now) {\n'
                                        '  if (problem === "key") return { setup: true, hero: "Add the key", line: "Open in Scriptable", foot: "", warn: true };\n'
                                        '  if (!d || d.day !== istDay(now)) {\n'
                                        '    return { hero: "No figures", line: problem ? "Can\'t reach the Fleet Monitor" : "Nothing sent today", foot: "", warn: true '
                                        '};\n'
                                        '  }\n'
                                        '  const t = d.totals, at = istTime(d.now), n = d.attention_count;\n'
                                        '  return {\n'
                                        '    d, tone: tone(t.mtm), hero: rupees(t.mtm), online: t.online + "/" + t.machines + " online",\n'
                                        '    allOnline: t.online === t.machines, line: t.open_legs ? plural(t.open_legs, "open leg") : "Nothing open",\n'
                                        '    foot: problem ? "Not updating since " + at : n ? n + (n === 1 ? " needs" : " need") + " attention" : "At " + at,\n'
                                        '    warn: !!problem || n > 0, offline: !!problem,\n'
                                        '  };\n'
                                        '}\n'
                                        '\n'
                                        '// ---- drawing ------------------------------------------------------------------------------------------------------\n'
                                        'function put(box, text, font, color, lines = 1) {\n'
                                        '  const t = box.addText(text);\n'
                                        '  t.font = font; t.textColor = new Color(color); t.lineLimit = lines; t.minimumScaleFactor = lines === 1 ? 0.6 : 1;\n'
                                        '  return t;\n'
                                        '}\n'
                                        'function line(box) { const s = box.addStack(); s.centerAlignContent(); return s; }\n'
                                        '\n'
                                        'function header(box, v) {\n'
                                        '  const h = line(box);\n'
                                        '  put(h, "Fleet MTM", Font.semiboldSystemFont(12), C.muted);\n'
                                        '  h.addSpacer();\n'
                                        '  if (v.online) put(h, v.online, Font.mediumSystemFont(11), v.allOnline ? C.up : C.warn);\n'
                                        '}\n'
                                        '\n'
                                        '// The figure is never squeezed: a tight row loses its leg count first, then the end of the name (widths are estimates).\n'
                                        'function fit(r, size, width) {\n'
                                        '  const left = width - 12 - (r.mark ? size + 3 : 0) - (r.value === null ? 0 : rupees(r.value).length * size * 0.59);\n'
                                        '  const need = (name, sub) => name.length * size * 0.52 + (sub ? 5 + sub.length * (size - 2) * 0.52 : 0);\n'
                                        '  let { name, sub } = r;\n'
                                        '  if (!r.warn && need(name, sub) > left) sub = "";\n'
                                        '  while (name.length > 6 && need(name, sub) > left) name = name.replace(/\\u2026$/, "").slice(0, -1).trimEnd() + "\\u2026";\n'
                                        '  return { ...r, name, sub };\n'
                                        '}\n'
                                        '\n'
                                        'function listRow(box, row, size, width) {\n'
                                        '  const r = fit(row, size, width), s = line(box);\n'
                                        '  if (r.mark) { put(s, r.mark, Font.systemFont(size - 4), r.markColor); s.addSpacer(5); }\n'
                                        '  put(s, r.name, Font.mediumSystemFont(size), C.text);\n'
                                        '  if (r.sub) { s.addSpacer(5); put(s, r.sub, Font.systemFont(size - 2), r.warn ? C.warn : C.muted); }\n'
                                        '  s.addSpacer(6);\n'
                                        '  s.addSpacer();\n'
                                        '  if (r.value !== null) put(s, rupees(r.value), Font.semiboldRoundedSystemFont(size), tone(r.value));\n'
                                        '}\n'
                                        '\n'
                                        'function list(box, all, room, size, gap, width) {\n'
                                        '  const shown = all.length > room ? all.slice(0, room - 1) : all;\n'
                                        '  shown.forEach((r, i) => { if (i) box.addSpacer(gap); listRow(box, r, size, width); });\n'
                                        '  if (all.length > shown.length) {\n'
                                        '    box.addSpacer(gap);\n'
                                        '    put(box, "+" + (all.length - shown.length) + " more", Font.systemFont(size - 2), C.muted);\n'
                                        '  }\n'
                                        '}\n'
                                        '\n'
                                        "// The day's line, 09:15 to 15:45, with a rule at zero.\n"
                                        'function chart(points, w, h) {\n'
                                        '  const p = points.filter(([m]) => m >= 555 && m <= 945);\n'
                                        '  if (p.length < 2) return null;\n'
                                        '  const v = p.map(q => q[1]), hi = Math.max(0, ...v), lo = Math.min(0, ...v), span = hi - lo || 1;\n'
                                        '  const x = m => ((m - 555) / 390) * w, y = q => 3 + ((hi - q) / span) * (h - 6);\n'
                                        '  const ink = tone(v[v.length - 1]);\n'
                                        '  const c = new DrawContext();\n'
                                        '  c.size = new Size(w, h); c.opaque = false; c.respectScreenScale = true;\n'
                                        '  const zero = new Path();\n'
                                        '  zero.move(new Point(0, y(0))); zero.addLine(new Point(w, y(0)));\n'
                                        '  const edge = p.map(([m, q]) => new Point(x(m), y(q)));\n'
                                        '  const area = new Path();\n'
                                        '  area.move(new Point(edge[0].x, y(0)));\n'
                                        '  edge.forEach(q => area.addLine(q));\n'
                                        '  area.addLine(new Point(edge[edge.length - 1].x, y(0))); area.closeSubpath();\n'
                                        '  c.addPath(area); c.setFillColor(new Color(ink, 0.18)); c.fillPath();\n'
                                        '  c.addPath(zero); c.setStrokeColor(new Color(C.rule)); c.setLineWidth(1); c.strokePath();\n'
                                        '  const day = new Path();\n'
                                        '  day.move(edge[0]); edge.slice(1).forEach(q => day.addLine(q));\n'
                                        '  c.addPath(day); c.setStrokeColor(new Color(ink)); c.setLineWidth(2); c.strokePath();\n'
                                        '  return c.getImage();\n'
                                        '}\n'
                                        '\n'
                                        'function summary(box, v) {\n'
                                        '  header(box, v);\n'
                                        '  box.addSpacer();\n'
                                        '  put(box, v.hero, Font.boldRoundedSystemFont(v.hero.length > 8 ? 22 : 27), v.tone || C.text);\n'
                                        '  box.addSpacer(3);\n'
                                        '  put(box, v.line, Font.mediumSystemFont(14), C.text);\n'
                                        '  box.addSpacer();\n'
                                        '  if (v.foot) put(box, v.foot, Font.systemFont(12), v.warn ? C.warn : C.muted);\n'
                                        '}\n'
                                        '\n'
                                        'function large(w, v) {\n'
                                        '  const d = v.d, t = d.totals;\n'
                                        '  header(w, v);\n'
                                        '  w.addSpacer(4);\n'
                                        '  const top = line(w);\n'
                                        '  put(top, v.hero, Font.boldRoundedSystemFont(32), v.tone);\n'
                                        '  top.addSpacer();\n'
                                        '  put(top, v.line, Font.mediumSystemFont(14), C.text);\n'
                                        '  w.addSpacer(3);\n'
                                        '  const split = [];\n'
                                        '  if (t.realised !== null && t.unrealised !== null) split.push("Closed " + rupees(t.realised), "Open " + '
                                        'rupees(t.unrealised));\n'
                                        '  if (d.series.length) {\n'
                                        '    const down = Math.max(t.mtm, ...d.series.map(q => q[1])) - t.mtm;\n'
                                        '    if (round(down) > 0) split.push("From high " + rupees(-down));\n'
                                        '  }\n'
                                        '  if (split.length) put(w, split.join("  \\u00B7  "), Font.systemFont(11), C.muted);\n'
                                        '  w.addSpacer(8);\n'
                                        '  const img = chart(d.series, 306, 64);\n'
                                        '  if (img) { const i = w.addImage(img); i.imageSize = new Size(306, 64); w.addSpacer(8); }\n'
                                        '  const calls = d.attention.slice(0, 2);\n'
                                        '  list(w, rows(d, "large"), 7 - calls.length + (img ? 0 : 3), 14, 5, 306);\n'
                                        '  w.addSpacer();\n'
                                        '  for (const a of calls) {\n'
                                        '    put(w, "! " + a.machine + ": " + a.text, Font.systemFont(12), C.warn);\n'
                                        '    w.addSpacer(3);\n'
                                        '  }\n'
                                        '  const more = d.attention_count - calls.length;          // the two above say themselves that they need attention\n'
                                        '  put(w, v.offline ? v.foot : (more > 0 ? more + " more to look at  \\u00B7  " : "") + "At " + istTime(d.now), '
                                        'Font.systemFont(12),\n'
                                        '      v.offline || more > 0 ? C.warn : C.muted);\n'
                                        '}\n'
                                        '\n'
                                        'function draw(v, family, now) {\n'
                                        '  const w = new ListWidget();\n'
                                        '  w.backgroundColor = new Color(C.bg);\n'
                                        '  w.setPadding(14, 16, 14, 16);\n'
                                        '  w.url = v.setup ? URLScheme.forRunningScript() : PORTAL + "/";\n'
                                        '  const hm = istTime(now), day = new Date((now + 19800) * 1000).getUTCDay();\n'
                                        '  const open = day > 0 && day < 6 && hm >= "09:00" && hm < "15:50";\n'
                                        '  w.refreshAfterDate = new Date((now + (open ? 5 : 30) * 60) * 1000);\n'
                                        '  if (!v.d || family === "small") summary(w, v);\n'
                                        '  else if (family === "medium") {\n'
                                        '    const both = w.addStack();\n'
                                        '    const left = both.addStack(); left.layoutVertically(); left.size = new Size(130, 0);\n'
                                        '    summary(left, v);\n'
                                        '    both.addSpacer(16);\n'
                                        '    const right = both.addStack(); right.layoutVertically();\n'
                                        '    right.addSpacer();\n'
                                        '    const r = rows(v.d, "medium");\n'
                                        '    if (r.length) list(right, r, 5, 13, 7, 160); else put(right, "No trades today", Font.systemFont(13), C.muted);\n'
                                        '    right.addSpacer();\n'
                                        '  } else large(w, v);\n'
                                        '  return w;\n'
                                        '}\n'
                                        '\n'
                                        '// ---- the figures --------------------------------------------------------------------------------------------------\n'
                                        'async function ask(key) {\n'
                                        '  const r = new Request(PORTAL + "/api/v1/widget");\n'
                                        '  r.headers = { Authorization: "Bearer " + key };\n'
                                        '  r.timeoutInterval = 10;\n'
                                        '  const d = await r.loadJSON();\n'
                                        '  if (r.response.statusCode === 401) return { problem: "key" };\n'
                                        '  if (r.response.statusCode !== 200 || !d.ok || !d.totals) throw new Error("HTTP " + r.response.statusCode);\n'
                                        '  return { d };\n'
                                        '}\n'
                                        '\n'
                                        'async function load() {\n'
                                        '  try {\n'
                                        '    if (!Keychain.contains(KEY)) return { problem: "key" };\n'
                                        '    const got = await ask(Keychain.get(KEY));\n'
                                        '    if (got.d) fm.writeString(CACHE, JSON.stringify(got.d));\n'
                                        '    return got;\n'
                                        '  } catch (e) {\n'
                                        '    console.log("Scalp Fleet: " + e);\n'
                                        '    let d = null;\n'
                                        '    try { if (fm.fileExists(CACHE)) d = JSON.parse(fm.readString(CACHE)); } catch (_) {}\n'
                                        '    return { d, problem: "offline" };\n'
                                        '  }\n'
                                        '}\n'
                                        '\n'
                                        'async function askForKey() {\n'
                                        '  const a = new Alert();\n'
                                        '  a.title = "Scalp Fleet key";\n'
                                        '  a.message = "On the Fleet Monitor open a machine, Support, Actions. Make a token with Can = phone widget, then paste it '
                                        'here.";\n'
                                        '  a.addSecureTextField("swt_\\u2026", "");\n'
                                        '  a.addAction("Save");\n'
                                        '  a.addCancelAction("Cancel");\n'
                                        '  if ((await a.presentAlert()) !== 0) return false;\n'
                                        '  const key = a.textFieldValue(0).trim();\n'
                                        '  if (!key.startsWith("swt_")) {          // a support token can change settings: it must not end up on a phone\n'
                                        '    const no = new Alert();\n'
                                        '    no.title = "Not a phone widget key"; no.message = "It starts with swt_. Nothing was saved."; no.addAction("OK");\n'
                                        '    await no.presentAlert();\n'
                                        '    return false;\n'
                                        '  }\n'
                                        '  Keychain.set(KEY, key);\n'
                                        '  return true;\n'
                                        '}\n'
                                        '\n'
                                        'let got = await load();\n'
                                        'if (!config.runsInWidget && got.problem === "key" && (await askForKey())) got = await load();\n'
                                        'const now = Date.now() / 1000;\n'
                                        'const family = config.widgetFamily || "large";\n'
                                        'const widget = draw(view(got.d, got.problem, now), family, now);\n'
                                        'Script.setWidget(widget);\n'
                                        'if (!config.runsInWidget) await widget.presentLarge();\n'
                                        'Script.complete();\n',
 'monitor_server/widget/fake_scriptable.mjs': '// monitor_server/widget/fake_scriptable.mjs — ── FLEET_WIDGET_20261223 ── a stand-in for the Scriptable app: runs '
                                              'ScalpFleet.js in\n'
                                              '// node and returns what it drew as a plain tree. Only the parts the widget uses; anything else throws, as on the phone.\n'
                                              'import fs from "node:fs";\n'
                                              'const AsyncFunction = (async () => {}).constructor;\n'
                                              'const SRC = new URL("./ScalpFleet.js", import.meta.url);\n'
                                              '\n'
                                              'const strict = (o, name) => new Proxy(o, {   // a misspelt method or property must fail here, not on the phone\n'
                                              '  get(t, k) { if (k in t || typeof k === "symbol" || k === "then" || k === "toJSON") return t[k]; throw new '
                                              'Error(`${name}.${String(k)} is not in Scriptable`); },\n'
                                              '  set(t, k, v) { if (!(k in t)) throw new Error(`${name}.${String(k)} is not in Scriptable`); t[k] = v; return true; },\n'
                                              '});\n'
                                              '\n'
                                              'function stack(kind) {\n'
                                              '  const n = { kind, children: [], vertical: kind === "widget", url: null, size: null, backgroundColor: null, '
                                              'refreshAfterDate: null,\n'
                                              '    padding: null, centered: false,\n'
                                              '    addText(text) { if (typeof text !== "string") throw new Error("addText needs a string, got " + typeof text);\n'
                                              '      const t = strict({ kind: "text", text, font: null, textColor: null, lineLimit: 0, minimumScaleFactor: 1 }, '
                                              '"WidgetText"); n.children.push(t); return t; },\n'
                                              '    addStack() { const s = stack("stack"); n.children.push(s); return s; },\n'
                                              '    addSpacer(length = null) { n.children.push({ kind: "spacer", length }); },\n'
                                              '    addImage(image) { const i = strict({ kind: "image", image, imageSize: null }, "WidgetImage"); n.children.push(i); '
                                              'return i; },\n'
                                              '    layoutVertically() { n.vertical = true; }, centerAlignContent() { n.centered = true; },\n'
                                              '    setPadding(...p) { n.padding = p; }, presented: null, async presentLarge() { n.presented = "large"; } };\n'
                                              '  return strict(n, kind);\n'
                                              '}\n'
                                              '\n'
                                              '/* answer: {status, body} | Error; family: null = opened in the app; typed: what is put in the key box (null = Cancel) '
                                              '*/\n'
                                              'export async function run({ answer, family = "small", key = "swt_test", files = {}, now = Date.UTC(2026, 11, 23, 8, 0), '
                                              'typed = null }) {\n'
                                              '  const out = { requests: [], alerts: [], files, chain: key ? { scalp_fleet_key: key } : {}, logs: [], widget: null, '
                                              'completed: false };\n'
                                              '  class FakeDate extends Date { constructor(...a) { if (a.length) super(...a); else super(now); } static now() { return '
                                              'now; } }\n'
                                              '  const font = (weight, design) => size => ({ size, weight, design });\n'
                                              '  const env = {\n'
                                              '    Date: FakeDate,\n'
                                              '    FileManager: { local: () => strict({ documentsDirectory: () => "/docs", joinPath: (a, b) => a + "/" + b, fileExists: '
                                              'p => p in files,\n'
                                              '      readString: p => files[p], writeString: (p, s) => { files[p] = s; } }, "FileManager") },\n'
                                              '    Keychain: strict({ contains: k => k in out.chain, get: k => { if (!(k in out.chain)) throw new Error("no such key"); '
                                              'return out.chain[k]; },\n'
                                              '      set: (k, v) => { out.chain[k] = v; } }, "Keychain"),\n'
                                              '    Request: class { constructor(url) { const r = strict({ url, headers: {}, timeoutInterval: 60, response: null, async '
                                              'loadJSON() {\n'
                                              '      out.requests.push({ url, headers: r.headers });\n'
                                              '      const a = typeof answer === "function" ? answer(r) : answer;\n'
                                              '      if (a instanceof Error) throw a;\n'
                                              '      r.response = { statusCode: a.status };\n'
                                              '      if (typeof a.body === "string") throw new Error("The data couldn\'t be read because it isn\'t in the correct '
                                              'format.");\n'
                                              '      return JSON.parse(JSON.stringify(a.body)); } }, "Request"); return r; } },\n'
                                              '    ListWidget: class { constructor() { return stack("widget"); } },\n'
                                              '    Color: class { constructor(hex, alpha = 1) { if (!/^#[0-9A-F]{6}$/i.test(hex)) throw new Error("bad colour " + hex); '
                                              'this.hex = hex; this.alpha = alpha; } },\n'
                                              '    Font: strict({ systemFont: font(400), mediumSystemFont: font(500), semiboldSystemFont: font(600), '
                                              'semiboldRoundedSystemFont: font(600, "rounded"),\n'
                                              '      boldRoundedSystemFont: font(700, "rounded") }, "Font"),\n'
                                              '    Size: class { constructor(w, h) { this.width = w; this.height = h; } },\n'
                                              '    Point: class { constructor(x, y) { if (!Number.isFinite(x) || !Number.isFinite(y)) throw new Error("bad point"); '
                                              'this.x = x; this.y = y; } },\n'
                                              '    Path: class { constructor() { this.d = ""; } move(p) { this.d += `M${p.x.toFixed(1)} ${p.y.toFixed(1)}`; } addLine(p) '
                                              '{ this.d += `L${p.x.toFixed(1)} ${p.y.toFixed(1)}`; }\n'
                                              '      closeSubpath() { this.d += "Z"; } },\n'
                                              '    DrawContext: class { constructor() { const im = { marks: [] }; let path, fill, stroke, width; const c = strict({ '
                                              'size: null, opaque: true, respectScreenScale: false,\n'
                                              '      addPath(p) { path = p.d; }, setFillColor(x) { fill = x; }, setStrokeColor(x) { stroke = x; }, setLineWidth(x) { '
                                              'width = x; },\n'
                                              '      fillPath() { im.marks.push({ d: path, fill }); }, strokePath() { im.marks.push({ d: path, stroke, width }); }, '
                                              'getImage: () => im }, "DrawContext"); return c; } },\n'
                                              '    Alert: class { constructor() { const a = { title: "", message: "", secure: false }; out.alerts.push(a); return '
                                              'strict(Object.assign(a, { addSecureTextField() { a.secure = true; }, addAction() {}, addCancelAction() {},\n'
                                              '      async presentAlert() { return a.secure && typed === null ? -1 : 0; }, textFieldValue: () => typed }), "Alert"); } '
                                              '},\n'
                                              '    URLScheme: { forRunningScript: () => "scriptable:///run/Scalp%20Fleet" },\n'
                                              '    Script: { setWidget: w => { out.widget = w; }, complete: () => { out.completed = true; } },\n'
                                              '    config: { runsInWidget: family !== null, widgetFamily: family },\n'
                                              '    console: { log: m => out.logs.push(String(m)) },\n'
                                              '  };\n'
                                              '  await new AsyncFunction(...Object.keys(env), fs.readFileSync(SRC, "utf8"))(...Object.values(env));\n'
                                              '  return out;\n'
                                              '}\n'
                                              '\n'
                                              'export function texts(n) { return n.kind === "text" ? [n.text] : n.kind === "stack" || n.kind === "widget" ? '
                                              'n.children.flatMap(texts) : []; }\n',
 'monitor_server/widget/test_scalp_fleet.mjs': '// monitor_server/widget/test_scalp_fleet.mjs — ── FLEET_WIDGET_20261223 ── (TD-330) TC-WIDGET-0006..0015\n'
                                               '// The iPhone widget, run in node on a stand-in for Scriptable (fake_scriptable.mjs): what each size shows, and what it\n'
                                               '// says when the key, the network or the figures are missing.   node monitor_server/widget/test_scalp_fleet.mjs\n'
                                               'import { run, texts } from "./fake_scriptable.mjs";\n'
                                               'let ok = 0; const bad = [];\n'
                                               'const check = (id, pass, what, extra) => { pass ? ok++ : bad.push(id); console.log(`  ${pass ? "PASS" : "FAIL"}  ${id} '
                                               '${what}${pass ? "" : "  [" + JSON.stringify(extra).slice(0, 400) + "]"}`); };\n'
                                               'const T = Date.UTC(2026, 11, 23, 8, 0) / 1000;             // 23 Dec 2026, 13:30 IST, a Wednesday\n'
                                               'const M = (label, o = {}) => ({ label, status: "ok", status_text: "Online", last_seen: T, kite: "ok", mtm: 0, open_legs: '
                                               '0, problem: false, ...o });\n'
                                               'const one = { ok: true, now: T, day: "2026-12-23", totals: { mtm: -7842.25, realised: -11865.75, unrealised: 4023.5, '
                                               'open_legs: 7, online: 1, machines: 1 },\n'
                                               '  series: [[540, 0], [560, 1500], [600, -3000], [810, -7842.25]], attention: [], attention_count: 0,\n'
                                               '  machines: [M("Dhivakar VPS", { mtm: -7842.25, open_legs: 7 })],\n'
                                               '  strategies: [{ name: "Icefield", mtm: -8391.5, open_legs: 5 }, { name: "Tigris 2", mtm: 2024.75, open_legs: 0 }, { '
                                               'name: "Velvet", mtm: -65, open_legs: 2 }] };\n'
                                               'const many = { ...one, totals: { ...one.totals, mtm: 125000, online: 5, machines: 6 }, attention_count: 2,\n'
                                               '  attention: [{ machine: "Ravi", text: "offline: no check-in for 12 min" }, { machine: "Anbu", text: "Kite not logged '
                                               'in; it cannot take trades" }],\n'
                                               '  machines: [M("Ravi", { status: "bad", status_text: "Offline", mtm: null, problem: true }), M("Anbu", { kite: "out", '
                                               'problem: true }), M("C", { open_legs: 1 }), M("D"), M("E"), M("F")] };\n'
                                               'const has = (t, ...w) => w.every(x => t.some(y => y.includes(x)));\n'
                                               'const good = body => ({ status: 200, body });\n'
                                               '\n'
                                               'let r = await run({ answer: good(one) }), t = texts(r.widget);\n'
                                               'check("TC-WIDGET-0006", has(t, "Fleet MTM", "\\u2212\\u20B97,842", "7 open legs", "1/1 online", "At 13:30") && '
                                               'r.completed && r.widget.url === "https://139-59-8-202.sslip.io/"\n'
                                               '  && r.requests.length === 1 && r.requests[0].url.endsWith("/api/v1/widget") && r.requests[0].headers.Authorization === '
                                               '"Bearer swt_test" && !r.requests[0].url.includes("swt_"),\n'
                                               '  "small: the fleet\'s MTM, open legs, machines online and the time; one request, the key in the header and never in the '
                                               'address; a tap opens the Fleet Monitor", t);\n'
                                               '\n'
                                               'r = await run({ answer: good(one), family: "medium" }); t = texts(r.widget);\n'
                                               'const m = texts((await run({ answer: good(many), family: "medium" })).widget);\n'
                                               'check("TC-WIDGET-0007", has(t, "Icefield", "5 legs", "\\u2212\\u20B98,392", "Tigris 2", "+\\u20B92,025", "Velvet") && '
                                               '!has(t, "Dhivakar VPS")\n'
                                               '  && has(m, "Ravi", "Offline", "Anbu", "Kite logged out", "+\\u20B91,25,000", "5/6 online", "2 need attention", "+2 '
                                               'more") && !has(m, "Icefield") && !m.includes("E"),\n'
                                               '  "medium: with one machine its strategies; with several the machines, those with a problem first, and \'+2 more\' when '
                                               'they do not all fit", [t, m]);\n'
                                               '\n'
                                               'r = await run({ answer: good(many), family: "large" }); t = texts(r.widget);\n'
                                               'const img = r.widget.children.find(c => c.kind === "image"), l1 = texts((await run({ answer: good(one), family: "large" '
                                               '})).widget);\n'
                                               'check("TC-WIDGET-0008", has(t, "Closed \\u2212\\u20B911,866", "Open +\\u20B94,024", "! Ravi: offline: no check-in for 12 '
                                               'min", "! Anbu: Kite not logged in", "At 13:30") && !has(t, "need attention")\n'
                                               '  && has(l1, "From high \\u2212\\u20B99,342", "Icefield") && img?.image.marks.length === 3 && !/^M0\\.0 '
                                               '.*L-/.test(img.image.marks[2].d),\n'
                                               '  "large: closed, open, from high, the day\'s line, the rows and the first two things that need attention", [t, l1]);\n'
                                               '\n'
                                               'r = await run({ answer: good(one), key: null }); t = texts(r.widget);\n'
                                               'check("TC-WIDGET-0009", has(t, "Add the key") && r.requests.length === 0 && r.widget.url.startsWith("scriptable:") && '
                                               'r.alerts.length === 0,\n'
                                               '  "with no key the Home Screen widget asks nothing of the network and a tap opens Scriptable", t);\n'
                                               '\n'
                                               'const files = {}; await run({ answer: good(one), files });\n'
                                               'r = await run({ answer: new Error("offline"), files, now: (T + 1800) * 1000 }); t = texts(r.widget);\n'
                                               'const next = texts((await run({ answer: new Error("offline"), files, now: (T + 86400) * 1000 })).widget), gate = '
                                               'texts((await run({ answer: { status: 502, body: "<html>" }, files })).widget);\n'
                                               'check("TC-WIDGET-0010", has(t, "\\u2212\\u20B97,842", "Not updating since 13:30") && has(next, "No figures", "Can\'t '
                                               'reach") && !has(next, "7,842") && has(gate, "Not updating since 13:30"),\n'
                                               '  "offline, or a server error page: the last figures of the same day with \'Not updating since\'; never yesterday\'s '
                                               'figures", [t, next, gate]);\n'
                                               '\n'
                                               'r = await run({ answer: { status: 401, body: { ok: false } }, files }); t = texts(r.widget);\n'
                                               'check("TC-WIDGET-0011", has(t, "Add the key") && !has(t, "7,842"), "a revoked key: the figures go and it asks for a '
                                               'key", t);\n'
                                               '\n'
                                               'r = await run({ answer: good(one), key: null, family: null, typed: " swt_new " });\n'
                                               'const cancel = await run({ answer: good(one), key: null, family: null }), wrong = await run({ answer: good(one), key: '
                                               'null, family: null, typed: "sst_full" });\n'
                                               'check("TC-WIDGET-0012", r.chain.scalp_fleet_key === "swt_new" && r.alerts[0].secure && r.widget.presented === "large" && '
                                               'has(texts(r.widget), "\\u2212\\u20B97,842")\n'
                                               '  && !cancel.chain.scalp_fleet_key && cancel.requests.length === 0 && !wrong.chain.scalp_fleet_key && '
                                               'wrong.requests.length === 0 && /Not a phone widget key/.test(wrong.alerts[1].title),\n'
                                               '  "opened in Scriptable it asks for the key once (hidden while typed), keeps it in the Keychain and shows the figures; a '
                                               'support token (sst_) is refused and never sent", [r.alerts, wrong.alerts]);\n'
                                               '\n'
                                               'const flat = { ...one, totals: { mtm: 0, realised: null, unrealised: null, open_legs: 0, online: 0, machines: 0 }, '
                                               'series: [], machines: [], strategies: [] };\n'
                                               'const flats = await Promise.all(["small", "medium", "large"].map(async family => texts((await run({ answer: good(flat), '
                                               'family })).widget)));\n'
                                               'const single = texts((await run({ answer: good({ ...one, totals: { ...one.totals, mtm: 0.4, open_legs: 1 }, '
                                               'attention_count: 1 }) })).widget);\n'
                                               'check("TC-WIDGET-0013", flats.every(x => has(x, "\\u20B90", "Nothing open")) && has(flats[1], "No trades today") && '
                                               'single.includes("1 open leg") && single.includes("1 needs attention") && single.includes("\\u20B90"),\n'
                                               '  "before the first trade every size draws: \\u20B90, nothing open, no chart; \'1 open leg\' and \'1 needs attention\' '
                                               'read right", [flats, single]);\n'
                                               '\n'
                                               'const mins = async ms => ((await run({ answer: good(one), now: ms })).widget.refreshAfterDate.getTime() - ms) / 60000;\n'
                                               'const w = [await mins(Date.UTC(2026, 11, 23, 8, 0)), await mins(Date.UTC(2026, 11, 23, 10, 25)), await '
                                               'mins(Date.UTC(2026, 11, 26, 8, 0))];\n'
                                               'check("TC-WIDGET-0014", w[0] === 5 && w[1] === 30 && w[2] === 30, "it asks for a refresh after 5 minutes from 09:00 to '
                                               '15:50 on weekdays, after 30 at other times", w);\n'
                                               'const long = { ...many, attention_count: 5, machines: [M("Ravi Hostinger VPS", { status: "bad", status_text: "Offline", '
                                               'mtm: -125430 }), M("Dhivakar Hostinger", { mtm: 125430, open_legs: 7 }), M("Anbu", { open_legs: 2, mtm: 10 })] };\n'
                                               'const lm = texts((await run({ answer: good(long), family: "medium" })).widget), ll = texts((await run({ answer: '
                                               'good(long), family: "large" })).widget);\n'
                                               'check("TC-WIDGET-0015", has(lm, "\\u2212\\u20B91,25,430", "+\\u20B91,25,430", "Offline", "2 legs") && !has(lm, "7 legs") '
                                               '&& lm.some(x => /^Ravi.*\\u2026$/.test(x)) && has(ll, "Ravi Hostinger VPS", "7 legs", "3 more to look at"),\n'
                                               '  "a tight row keeps its whole figure and its warning: the leg count goes first, then the end of the name; the large '
                                               'size has room for all of it", [lm, ll]);\n'
                                               'console.log(`\\n${ok} passed, ${bad.length} failed`); process.exit(bad.length ? 1 : 0);\n',
 'monitor_server/test_fleet_widget.py': '# monitor_server/test_fleet_widget.py — ── FLEET_WIDGET_20261223 ── (TD-330) TC-WIDGET-0001..0005\n'
                                        "# The iPhone widget's address and its key, end to end on the real FastAPI app under uvicorn on a free local port, with\n"
                                        '# throw-away databases.   python3 monitor_server/test_fleet_widget.py\n'
                                        'import atexit\n'
                                        'import json\n'
                                        'import os\n'
                                        'import re\n'
                                        'import shutil\n'
                                        'import socket\n'
                                        'import sqlite3\n'
                                        'import sys\n'
                                        'import tempfile\n'
                                        'import threading\n'
                                        'import time\n'
                                        'from pathlib import Path\n'
                                        '\n'
                                        'HERE = Path(__file__).resolve().parent\n'
                                        'TMP = Path(tempfile.mkdtemp(prefix="monsrv_widget_"))\n'
                                        '(TMP / "secrets").mkdir()\n'
                                        'atexit.register(shutil.rmtree, TMP, True)\n'
                                        'os.environ.update(MONSRV_DB=str(TMP / "monitor.db"), MONSRV_LICENSE_DB=str(TMP / "licenses.db"),\n'
                                        '                  MONSRV_SECRETS_DIR=str(TMP / "secrets"), MONSRV_LICENSE_TELEGRAM=str(TMP / "tg.json"),\n'
                                        '                  MONSRV_INSECURE_COOKIE="1", MONSRV_NO_WATCHER="1", MONSRV_LATEST_URLS="", MONSRV_NEW_MACHINES="auto")\n'
                                        'sys.path.insert(0, str(HERE))\n'
                                        'with sqlite3.connect(TMP / "licenses.db") as c:\n'
                                        '    c.execute("CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)")\n'
                                        '    c.executemany("INSERT INTO licenses VALUES (?,?,?,?,?)", [("KEY-RAVI", "Ravi VPS", "STANDARD", "HW-RAVI", 0),\n'
                                        '                                                              ("KEY-DHIV", "Dhivakar VPS", "ADMIN", "HW-DHIV", 0)])\n'
                                        '\n'
                                        'import httpx      # noqa: E402\n'
                                        'import uvicorn    # noqa: E402\n'
                                        'import auth       # noqa: E402\n'
                                        'import pages      # noqa: E402\n'
                                        'import relay      # noqa: E402\n'
                                        'import server     # noqa: E402\n'
                                        'import support    # noqa: E402\n'
                                        '\n'
                                        'relay._ensure_worker = lambda: None          # nothing is sent\n'
                                        'FAILS, OK = [], [0]\n'
                                        '\n'
                                        '\n'
                                        'def check(n, c, d=""):\n'
                                        '    if c:\n'
                                        '        OK[0] += 1\n'
                                        '        print(f"  PASS  {n}")\n'
                                        '    else:\n'
                                        '        FAILS.append(n)\n'
                                        '        print(f"  FAIL  {n}  [{str(d)[:400]}]")\n'
                                        '\n'
                                        '\n'
                                        's = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()\n'
                                        'uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="warning"))\n'
                                        'threading.Thread(target=uv.run, daemon=True).start()\n'
                                        'for _ in range(200):\n'
                                        '    if uv.started:\n'
                                        '        break\n'
                                        '    time.sleep(0.05)\n'
                                        'BASE = f"http://127.0.0.1:{PORT}"\n'
                                        '\n'
                                        '\n'
                                        'def row(sid, name, gross, legs):\n'
                                        '    return {"id": sid, "codename": name, "state": "OPEN" if legs else "CLOSED", "gross": gross, "open_legs": legs, '
                                        '"closed_trades": 1}\n'
                                        '\n'
                                        '\n'
                                        'def ingest(key, hw, totals, rows, broker, events=()):\n'
                                        '    r = httpx.post(BASE + "/api/v1/ingest", json={\n'
                                        '        "key": key, "machine_id": hw, "app_version": "12.0.116", "epoch": "E1", "events": list(events),\n'
                                        '        "snapshot": {"day": pages.now_ist_day(), "market_open": True, "totals": totals, "rows": rows, "broker": broker}})\n'
                                        '    assert r.status_code == 200, r.text\n'
                                        '\n'
                                        '\n'
                                        'ingest("KEY-DHIV", "HW-DHIV", {"gross": -8391.5, "realised": -12000.0, "unrealised": 3608.5, "charges": 800.0, "open_legs": '
                                        '5},\n'
                                        '       [row("IC_V4", "Icefield", -8456.5, 5), row("VET_V1", "Velvet", 65.0, 0)], {"logged_in": True, "trade_ready": True, '
                                        '"checked_at": time.time()})\n'
                                        'ingest("KEY-RAVI", "HW-RAVI", {"gross": 1000.25, "realised": 0.0, "unrealised": 1000.25, "charges": 0.0, "open_legs": 2},\n'
                                        '       [row("VET_V1", "Velvet", 1000.25, 2)], {"logged_in": False, "trade_ready": False, "checked_at": time.time()})\n'
                                        '\n'
                                        'sec = auth.add_user("anbu", "admin-pass-12345", "admin")\n'
                                        'sess = auth.login("anbu", "admin-pass-12345", auth.totp_at(sec, int(time.time() // 30)), "127.0.0.1")\n'
                                        'web = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)\n'
                                        'web.cookies.set(auth.COOKIE, sess["token"])\n'
                                        'csrf = auth.session(sess["token"])["csrf"]\n'
                                        '\n'
                                        '\n'
                                        'def bearer(tok):\n'
                                        '    return {"Authorization": "Bearer " + tok}\n'
                                        '\n'
                                        '\n'
                                        'def make(scope):\n'
                                        '    r = web.post("/machine/KEY-DHIV/support/token", data={"csrf": csrf, "action": "new", "label": "iPhone", "scope": scope})\n'
                                        '    return re.search(r"(s[sw]t_[A-Za-z0-9_-]{20,})", r.text).group(1), r.text\n'
                                        '\n'
                                        '\n'
                                        'wtok, wpage = make("widget")\n'
                                        'rtok, rpage = make("read")\n'
                                        'ftok, _ = make("full")\n'
                                        '\n'
                                        '# ── TC-WIDGET-0001 the key on Support → Actions\n'
                                        'form = web.get("/machine/KEY-DHIV/support?tab=actions").text\n'
                                        'check("TC-WIDGET-0001 Support → Actions offers \'phone widget (fleet summary only)\'; its key starts with swt_, is shown once '
                                        'with where "\n'
                                        '      "to paste it, and is listed as \'phone widget\'; the other two kinds keep their sst_ key and their words",\n'
                                        '      wtok.startswith("swt_") and rtok.startswith("sst_") and ftok.startswith("sst_") and \'value="widget"\' in form\n'
                                        '      and "Scalp Fleet in Scriptable" in wpage and "scalp-support token save" not in wpage and "scalp-support token save" in '
                                        'rpage\n'
                                        '      and wtok not in form and "<td>phone widget</td>" in form and "<td>read only</td>" in form and "<td>read and change</td>" '
                                        'in form, wtok[:4])\n'
                                        '\n'
                                        "# ── TC-WIDGET-0002 what it answers: the website's own numbers, nothing private\n"
                                        'j = httpx.get(BASE + "/api/v1/widget", headers=bearer(wtok))\n'
                                        'd = j.json()\n'
                                        'app = httpx.get(BASE + "/api/v1/app/fleet", headers=bearer(sess["token"])).json()\n'
                                        'blob = json.dumps(d)\n'
                                        'check("TC-WIDGET-0002 the answer carries the Fleet page\'s own totals, machines (a problem first), strategies with their open '
                                        'legs, the day\'s "\n'
                                        '      "line and what needs attention, and no licence key, account name or legs",\n'
                                        '      j.status_code == 200 and d["ok"] and all(d["totals"][k] == app["totals"][k] for k in d["totals"]) and '
                                        'd["totals"]["open_legs"] == 7\n'
                                        '      and [m["label"] for m in d["machines"]] == ["Ravi VPS", "Dhivakar VPS"] and d["machines"][0]["kite"] == "out"\n'
                                        '      and {x["name"]: x["open_legs"] for x in d["strategies"]} == {"Velvet": 2, "Icefield": 5} and d["series"] == '
                                        'app["fleet_series"]\n'
                                        '      and d["attention_count"] == len(app["attention"]) + app["attention_more"] and j.headers.get("cache-control") == '
                                        '"no-store"\n'
                                        '      and not re.search(r"KEY-|HW-|anbu|detail|username", blob), blob)\n'
                                        '\n'
                                        '# ── TC-WIDGET-0003 the key opens nothing else\n'
                                        'doors = [("GET", "/api/v1/app/fleet"), ("GET", "/api/v1/support/machines"), ("GET", "/api/v1/support/digest"), ("GET", '
                                        '"/api/v1/app/trades"),\n'
                                        '         ("POST", "/api/v1/support/KEY-DHIV/ask"), ("POST", "/api/v1/support/report"), ("GET", '
                                        '"/api/v1/app/support/KEY-DHIV")]\n'
                                        'codes = {p: httpx.request(m, BASE + p, headers=bearer(wtok), json={"kind": "logs"} if m == "POST" else None).status_code for m, '
                                        'p in doors}\n'
                                        'home = httpx.get(BASE + "/", headers=bearer(wtok), follow_redirects=False)\n'
                                        'check("TC-WIDGET-0003 the widget key is refused by every other address (support, settings, restart, logs, the app\'s pages, the '
                                        'website)",\n'
                                        '      all(c == 401 for c in codes.values()) and home.status_code in (302, 303, 307), (codes, home.status_code))\n'
                                        '\n'
                                        '# ── TC-WIDGET-0004 who is refused\n'
                                        'other = {n: httpx.get(BASE + "/api/v1/widget", headers=h).status_code for n, h in {\n'
                                        '    "none": {}, "junk": bearer("swt_" + "x" * 40), "read": bearer(rtok), "full": bearer(ftok), "session": '
                                        'bearer(sess["token"])}.items()}\n'
                                        'old = support.check_token(wtok)              # what every door did before this change: only an sst_ key is looked up\n'
                                        'tid = next(t["id"] for t in support.list_tokens("anbu") if t["scope"] == "widget")\n'
                                        'web.post("/machine/KEY-DHIV/support/token", data={"csrf": csrf, "action": "revoke", "token_id": tid})\n'
                                        'gone = httpx.get(BASE + "/api/v1/widget", headers=bearer(wtok)).status_code\n'
                                        'wtok2, _ = make("widget")\n'
                                        'live = httpx.get(BASE + "/api/v1/widget", headers=bearer(wtok2)).status_code\n'
                                        'with sqlite3.connect(TMP / "monitor.db") as c:\n'
                                        '    c.execute("UPDATE users SET disabled=1 WHERE username=\'anbu\'")\n'
                                        'off = httpx.get(BASE + "/api/v1/widget", headers=bearer(wtok2)).status_code\n'
                                        'with sqlite3.connect(TMP / "monitor.db") as c:\n'
                                        '    c.execute("UPDATE users SET disabled=0 WHERE username=\'anbu\'")\n'
                                        'check("TC-WIDGET-0004 the address refuses no key, a made-up key, a support token and a website sign-in; a revoked key and the '
                                        'key of a "\n'
                                        '      "switched-off account stop working at once", all(v == 401 for v in other.values()) and old is None and gone == 401 and '
                                        'live == 200 and off == 401,\n'
                                        '      (other, old, gone, live, off))\n'
                                        '\n'
                                        '# ── TC-WIDGET-0005 a runaway phone\n'
                                        'hits = [httpx.get(BASE + "/api/v1/widget", headers=bearer(wtok2)).status_code for _ in range(server.INGEST_PER_MIN + 3)]\n'
                                        'check("TC-WIDGET-0005 more than 60 requests a minute with one key answer 429", hits[0] == 200 and hits[-1] == 429, hits[-5:])\n'
                                        '\n'
                                        'if "--answer" in sys.argv:                   # the widget\'s own test data can be checked against a real answer\n'
                                        '    print("ANSWER " + blob)\n'
                                        'uv.should_exit = True\n'
                                        'print(f"\\n{OK[0]} passed, {len(FAILS)} failed")\n'
                                        'sys.exit(1 if FAILS else 0)\n'}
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
            d = os.path.dirname(p)
            if os.path.isdir(os.path.join(d, "__pycache__")) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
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
done, made = [], []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for d in reversed(made):
        shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
        if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map()
try:
    for p, cur, new in plan:
        d = os.path.dirname(p)
        if not os.path.isdir(d): os.makedirs(d); made.append(d)
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="fleet_widget_")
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
print(f"ok {FENCE} applied. Next: commit the changed files and this script, then run monitor_server/deploy-monitor.command.")
