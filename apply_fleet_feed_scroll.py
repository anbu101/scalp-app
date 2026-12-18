#!/usr/bin/env python3
# apply_fleet_feed_scroll.py — fence FLEET_FEED_SCROLL_20261218 (TD-301)
# 18 Dec 2026, asked by Anbu after seeing v12.0.99's Fleet page (TD-300) on the website: "remove the 'Today' column at
# the end of the table so that it doesn't look cramped" and "have separate scroll bar to Live Feed (should be invisible
# when idle)". Same on the app's Fleet page.
#
# Website (goes live with ./monitor_server/deploy-monitor.command):
#   edit  monitor_server/pages.py            the machines table loses its Today column (the day's line); the live
#                                             feed box is as tall as the left column and its list scrolls on its own,
#                                             the bar hidden until the pointer is over it (one column on a narrow
#                                             screen: the list is capped at 480 px); app.js keeps a scrolled list's
#                                             place across the 3-second refresh (data-keep-scroll)
# App (ships with the next app release):
#   edit  frontend/src/pages/Fleet.jsx       the same: no Today column; the feed list scrolls on its own (phone: 480 px)
#   edit  frontend/src/index.css             .fleet-feed-scroll: thin bar, shown on hover only, in every theme
# Tests: monitor_server/test_monitor_server.py TC-MONSRV-0188 (and 0187 no longer expects the Today column);
#        frontend/scripts/test_fleet_views.mjs TC-FLEETAPP-0050 (and 0049 no longer expects the Today column).
# Run: python3 apply_fleet_feed_scroll.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "FLEET_FEED_SCROLL_20261218"
PARENTS = {'frontend/scripts/test_fleet_views.mjs': 'FLEET_DASH_LAYOUT_20261218',
 'frontend/src/index.css': 'THEME_THALAPATHY_20260906',
 'frontend/src/pages/Fleet.jsx': 'FLEET_DASH_LAYOUT_20261218',
 'monitor_server/pages.py': 'FLEET_DASH_LAYOUT_20261218',
 'monitor_server/test_monitor_server.py': 'FLEET_DASH_LAYOUT_20261218'}
EDITS = {'frontend/scripts/test_fleet_views.mjs': [('  ok(heads.join("|") === "Machine|Velvet|Icefield|MTM today|Booked after charges|Today", `columns '
                                            '${heads.join("|")}`);\n'
                                            '  const rows = [...p.el.querySelectorAll(\'[data-testid="fleet-machine"]\')].map((r) => [...r.children].map((c) '
                                            '=> norm(c.textContent)));\n'
                                            '  ok(rows.length === 3 && rows[0][0].startsWith("Ravi <b>") && rows[0][1] === "−₹2,500●3 tr · 2 legs open" && '
                                            'rows[0][2] === "+₹500" + "1 tr"\n'
                                            '    && rows[0][3] === "−₹2,000" && rows[0][4] === "−₹3,090" && rows[1][2] === "·" && rows[1][4] === "+₹1,200" && '
                                            'rows[2][3] === "—" && rows[2][4] === "—",\n'
                                            '    `rows ${JSON.stringify(rows)}`);\n'
                                            '  ok(!p.el.querySelector(\'[data-testid="fleet-matrix"] b b\') && '
                                            'p.el.querySelector(\'[data-testid="fleet-matrix"]\').innerHTML.includes("Ravi &lt;b&gt;"), "a machine name was '
                                            'drawn as HTML");\n'
                                            '  const total = [...p.el.querySelector(\'[data-testid="fleet-matrix-total"]\').children].map((c) => '
                                            'norm(c.textContent));\n'
                                            '  ok(total.join("|") === "Fleet|−₹5,292" + "2 mach.|+₹500" + "1 mach.|−₹4,792|−₹1,890|", `fleet row '
                                            '${total.join("|")}`);\n',
                                            '  ok(heads.join("|") === "Machine|Velvet|Icefield|MTM today|Booked after charges", `columns '
                                            '${heads.join("|")}`);   // FLEET_FEED_SCROLL_20261218: no Today column\n'
                                            '  const rows = [...p.el.querySelectorAll(\'[data-testid="fleet-machine"]\')].map((r) => [...r.children].map((c) '
                                            '=> norm(c.textContent)));\n'
                                            '  ok(rows.length === 3 && rows[0][0].startsWith("Ravi <b>") && rows[0][1] === "−₹2,500●3 tr · 2 legs open" && '
                                            'rows[0][2] === "+₹500" + "1 tr"\n'
                                            '    && rows[0][3] === "−₹2,000" && rows[0][4] === "−₹3,090" && rows[1][2] === "·" && rows[1][4] === "+₹1,200" && '
                                            'rows[2][3] === "—" && rows[2][4] === "—",\n'
                                            '    `rows ${JSON.stringify(rows)}`);\n'
                                            '  ok(!p.el.querySelector(\'[data-testid="fleet-matrix"] b b\') && '
                                            'p.el.querySelector(\'[data-testid="fleet-matrix"]\').innerHTML.includes("Ravi &lt;b&gt;"), "a machine name was '
                                            'drawn as HTML");\n'
                                            '  const total = [...p.el.querySelector(\'[data-testid="fleet-matrix-total"]\').children].map((c) => '
                                            'norm(c.textContent));\n'
                                            '  ok(total.join("|") === "Fleet|−₹5,292" + "2 mach.|+₹500" + "1 mach.|−₹4,792|−₹1,890", `fleet row '
                                            '${total.join("|")}`);\n'),
                                           ('\nconsole.log(`\\n${pass} passed, ${fail} failed`);\n',
                                            '\n'
                                            '// ── FLEET_FEED_SCROLL_20261218 ── (TD-301) no Today column; the live feed scrolls on its own '
                                            '─────────────────────────────\n'
                                            'await tc("TC-FLEETAPP-0050", "The machines table has no Today column (Booked after charges is the last; every row '
                                            'has as many cells "\n'
                                            '  + "as the header; no line drawn in the table); the live feed\'s list scrolls on its own inside a box as tall as '
                                            'the left column, "\n'
                                            '  + "its bar shown on hover only; on a phone the list is capped at 480 px", async () => {\n'
                                            '  localStorage.clear();\n'
                                            '  const ms = [{ ...heroMachine("K-1", "Ravi", [[600, 500], [602, -2000]], -2000), booked: -3090.5,\n'
                                            '    strategies: [{ name: "Velvet", mtm: -2000, in_trade: true, closed_trades: 3, open_legs: 2 }] }];\n'
                                            '  const data = heroData({ mtm: -2000, realised: 1000, unrealised: -3000, booked: -3090.5 }, ms, fleetLine);\n'
                                            '  data.data.strategies = [{ name: "Velvet", machines: 1, mtm: -2000 }];\n'
                                            '  data.data.feed = Array.from({ length: 30 }, (_, i) => ({ ts: NOW - i * 600, icon: "➕", kind: "TRADE_ENTRY", '
                                            'key: "K-1", machine: "Ravi", text: `entry ${i}` }));\n'
                                            '  ROUTES = { data, [IDX]: idxAnswer };\n'
                                            '  const p = fresh("/fleet");\n'
                                            '  await until(() => p.el.querySelector(\'[data-testid="fleet-matrix"]\') && '
                                            'p.el.querySelector(\'[data-testid="fleet-feed-list"]\'), "the table and the feed");\n'
                                            '  const heads = [...p.el.querySelectorAll(\'[data-testid="fleet-matrix"] th\')].map((x) => x.textContent);\n'
                                            '  ok(heads[heads.length - 1] === "Booked after charges" && !heads.includes("Today"), `columns '
                                            '${heads.join("|")}`);\n'
                                            '  const trs = [...p.el.querySelectorAll(\'[data-testid="fleet-matrix"] tr\')];\n'
                                            '  ok(trs.every((r) => r.children.length === heads.length), `cells per row ${trs.map((r) => '
                                            'r.children.length).join(",")}`);\n'
                                            '  ok(!p.el.querySelector(\'[data-testid="fleet-matrix"] svg\'), "a line is still drawn in the table");\n'
                                            '  const feed = p.el.querySelector(\'[data-testid="fleet-feed"]\'), list = '
                                            'p.el.querySelector(\'[data-testid="fleet-feed-list"]\');\n'
                                            '  ok(feed.style.display === "flex" && feed.style.flexDirection === "column", `feed box '
                                            '${feed.getAttribute("style")}`);\n'
                                            '  ok(list.className.includes("fleet-feed-scroll") && list.style.overflowY === "auto" && '
                                            'list.style.flex.startsWith("1 1 0") && list.style.contain === "size",\n'
                                            '    `feed list ${list.getAttribute("style")}`);\n'
                                            '  ok(list.children.length === 30 && feed.contains(list), `feed items ${list.children.length}`);\n'
                                            '  p.unmount();\n'
                                            '  const q = fresh("/fleet", 390);\n'
                                            '  await until(() => q.el.querySelector(\'[data-testid="fleet-feed-list"]\'), "the phone page");\n'
                                            '  const ql = q.el.querySelector(\'[data-testid="fleet-feed-list"]\');\n'
                                            '  ok(ql.style.maxHeight === "480px" && ql.style.overflowY === "auto" && ql.style.contain === "", `phone feed list '
                                            '${ql.getAttribute("style")}`);\n'
                                            '  q.unmount();\n'
                                            '  const css = '
                                            'createRequire(import.meta.url)("fs").readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), '
                                            '"../src/index.css"), "utf8");\n'
                                            '  ok(css.includes(".fleet-feed-scroll { scrollbar-width: thin; scrollbar-color: transparent transparent; }")\n'
                                            '    && css.includes(".fleet-feed-scroll:hover { scrollbar-color:"), "the feed\'s scroll bar is not hidden until '
                                            'hover");\n'
                                            '});\n'
                                            '\n'
                                            'console.log(`\\n${pass} passed, ${fail} failed`);\n')],
 'frontend/src/index.css': [('.small { font-size:0.9rem; color:#9fb3c8; }\n',
                             '.small { font-size:0.9rem; color:#9fb3c8; }\n'
                             '\n'
                             "/* ── FLEET_FEED_SCROLL_20261218 ── the Fleet page's live feed scrolls on its own; its bar shows only on hover */\n"
                             '.fleet-feed-scroll { scrollbar-width: thin; scrollbar-color: transparent transparent; }\n'
                             '.fleet-feed-scroll:hover { scrollbar-color: rgba(127, 127, 127, 0.45) transparent; }\n'
                             '.fleet-feed-scroll::-webkit-scrollbar { width: 6px !important; height: 6px !important; }\n'
                             '.fleet-feed-scroll::-webkit-scrollbar-track { background: transparent !important; }\n'
                             '.fleet-feed-scroll::-webkit-scrollbar-thumb { background: transparent !important; border: 0 !important; border-radius: 3px; }\n'
                             '.fleet-feed-scroll:hover::-webkit-scrollbar-thumb { background: rgba(127, 127, 127, 0.45) !important; }\n')],
 'frontend/src/pages/Fleet.jsx': [(" * its Booked after charges (closed trades minus charges: the day's actual P&L so far) and its line; the fleet's sums\n"
                                   ' * in the last row. Texts from machines are plain text. */\n',
                                   " * its Booked after charges (closed trades minus charges: the day's actual P&L so far); the fleet's sums in the last\n"
                                   ' * row. ── FLEET_FEED_SCROLL_20261218 ── the Today line column is gone (Anbu: the table looked cramped). Texts from '
                                   'machines are plain text. */\n'),
                                  ('            <th style={{ ...th, whiteSpace: "normal", lineHeight: 1.25, minWidth: 84 }} title="Closed trades after '
                                   'charges: the actual P&L of the day so far">Booked after charges</th>\n'
                                   '            <th style={th}>Today</th>\n'
                                   '          </tr></thead>\n',
                                   '            <th style={{ ...th, whiteSpace: "normal", lineHeight: 1.25, minWidth: 84 }} title="Closed trades after '
                                   'charges: the actual P&L of the day so far">Booked after charges</th>\n'
                                   '          </tr></thead>\n'),
                                  ('                  <td style={tot} data-col="booked">{money(m.booked, m.has_numbers)}</td>\n'
                                   '                  <td style={{ ...td, padding: "0 2px" }}><Spark points={m.series} width={80} height={28} fill={false} '
                                   '/></td>\n',
                                   '                  <td style={tot} data-col="booked">{money(m.booked, m.has_numbers)}</td>   {/* ── '
                                   'FLEET_FEED_SCROLL_20261218 ── no Today column */}\n'),
                                  ('              <td style={{ ...fleetTd, fontWeight: 700, fontSize: 15 }} data-col="booked">{money(t.booked)}</td>\n'
                                   '              <td style={fleetTd} />\n'
                                   '            </tr>\n',
                                   '              <td style={{ ...fleetTd, fontWeight: 700, fontSize: 15 }} data-col="booked">{money(t.booked)}</td>\n'
                                   '            </tr>\n'),
                                  ('        <div style={{ ...box, padding: spacing.md }} data-testid="fleet-feed">\n'
                                   '          <div style={h4}>\n'
                                   '            <span>Live feed</span>\n'
                                   '            <button type="button" style={{ ...linkBtn, padding: "2px 8px", fontSize: 11 }}\n'
                                   '              onClick={() => go("timeline")}>Timeline →</button>\n'
                                   '          </div>\n'
                                   '          {(d.feed || []).length === 0 && <div style={small}>Nothing yet today.</div>}\n',
                                   '        {/* ── FLEET_FEED_SCROLL_20261218 ── the feed is as tall as the left column and scrolls on its own (its bar shows '
                                   'on\n'
                                   '            hover only: index.css .fleet-feed-scroll); a phone, one column, caps it instead */}\n'
                                   '        <div style={{ ...box, padding: spacing.md, display: "flex", flexDirection: "column", minHeight: 320 }} '
                                   'data-testid="fleet-feed">\n'
                                   '          <div style={h4}>\n'
                                   '            <span>Live feed</span>\n'
                                   '            <button type="button" style={{ ...linkBtn, padding: "2px 8px", fontSize: 11 }}\n'
                                   '              onClick={() => go("timeline")}>Timeline →</button>\n'
                                   '          </div>\n'
                                   '          {(d.feed || []).length === 0 && <div style={small}>Nothing yet today.</div>}\n'
                                   '          <div className="fleet-feed-scroll" data-testid="fleet-feed-list" style={isMobile ? { maxHeight: 480, overflowY: '
                                   '"auto" }\n'
                                   '            : { flex: "1 1 0", minHeight: 0, contain: "size", overflowY: "auto", marginRight: -spacing.sm, paddingRight: '
                                   'spacing.sm }}>\n'),
                                  ('            </div>\n          ))}\n        </div>\n      </div>\n',
                                   '            </div>\n          ))}\n          </div>\n        </div>\n      </div>\n')],
 'monitor_server/pages.py': [('.feed{padding:0 14px 10px}.ev{display:flex;gap:9px;padding:8px 0;border-top:1px solid '
                              'var(--line);font-size:13px;align-items:flex-start}\n',
                              '.feed{padding:0 14px 10px}\n'
                              '.side.fl>.box{display:flex;flex-direction:column;min-height:320px}\n'
                              '.side.fl>.box>.feed{flex:1 1 0;min-height:0;contain:size;overflow-y:auto;scrollbar-width:thin;scrollbar-color:transparent '
                              'transparent}\n'
                              '.side.fl>.box>.feed:hover,.side.fl>.box>.feed:focus-within{scrollbar-color:var(--line2) '
                              'transparent}.ev{display:flex;gap:9px;padding:8px 0;border-top:1px solid var(--line);font-size:13px;align-items:flex-start}\n'),
                             ("function badge(){var b=m.querySelector('#nbv');if(!b)return;var n=b.getAttribute('data-n');\n"
                              "var all=document.querySelectorAll('.nb');for(var i=0;i<all.length;i++){all[i].textContent=n;all[i].hidden=(n==='0');}}\n"
                              'function poll(){if(!m||busy||document.hidden||typing())return;busy=true;\n'
                              "fetch(purl(),{headers:{'X-Partial':'1'},credentials:'same-origin',cache:'no-store'}).then(function(r){\n"
                              "if(r.redirected||r.url.indexOf('/login')>=0){location.href='/login';return null;}if(!r.ok)throw new Error(r.status);return "
                              'r.text();\n'
                              "}).then(function(t){if(t===null)return;if(t!==m.getAttribute('data-h')){var "
                              "op=opened();m.innerHTML=t;m.setAttribute('data-h',t);reopen(op);badge();tails();conds();}\n",
                              "function kept(){var o={},e=m.querySelectorAll('[data-keep-scroll]');for(var "
                              "i=0;i<e.length;i++)o[e[i].getAttribute('data-keep-scroll')]=e[i].scrollTop;return o;}\n"
                              "function rekeep(o){var e=m.querySelectorAll('[data-keep-scroll]');for(var i=0;i<e.length;i++){var "
                              "v=o[e[i].getAttribute('data-keep-scroll')];if(v)e[i].scrollTop=v;}}/* FLEET_FEED_SCROLL_20261218: a box that scrolls on its own "
                              'keeps its place across the refresh */\n'
                              "function badge(){var b=m.querySelector('#nbv');if(!b)return;var n=b.getAttribute('data-n');\n"
                              "var all=document.querySelectorAll('.nb');for(var i=0;i<all.length;i++){all[i].textContent=n;all[i].hidden=(n==='0');}}\n"
                              'function poll(){if(!m||busy||document.hidden||typing())return;busy=true;\n'
                              "fetch(purl(),{headers:{'X-Partial':'1'},credentials:'same-origin',cache:'no-store'}).then(function(r){\n"
                              "if(r.redirected||r.url.indexOf('/login')>=0){location.href='/login';return null;}if(!r.ok)throw new Error(r.status);return "
                              'r.text();\n'
                              "}).then(function(t){if(t===null)return;if(t!==m.getAttribute('data-h')){var "
                              "op=opened(),ks=kept();m.innerHTML=t;m.setAttribute('data-h',t);reopen(op);rekeep(ks);badge();tails();conds();}\n"),
                             ('@media (max-width:1100px){.side.fl{grid-template-columns:1fr}}\n',
                              '@media (max-width:1100px){.side.fl{grid-template-columns:1fr}.side.fl>.box>.feed{contain:none;max-height:480px}}\n'),
                             ('    return (f\'<div class="box"><h4>{head} {title_link}</h4><div class="feed">\'\n',
                              '    return (f\'<div class="box"><h4>{head} {title_link}</h4><div class="feed" data-keep-scroll="feed">\'\n'),
                             ('        line = _series(series.get(key, []))\n'
                              '        trend = spark(line, 96, 28, "neg" if (mtm or 0) < 0 else "pos", fill=False) if len(line) > 1 else ""\n'
                              '        tds = []\n',
                              '        line = _series(series.get(key, []))\n        tds = []\n'),
                             ('                   f\'<td class="tot" data-col="booked">{money(booked_net(tot)) if tot else "—"}</td>\'   # ── '
                              'FLEET_DASH_LAYOUT_20261218 ── its own column\n'
                              "                   f'<td>{trend}</td></tr>')\n",
                              '                   f\'<td class="tot" data-col="booked">{money(booked_net(tot)) if tot else "—"}</td></tr>\')   # ── '
                              'FLEET_DASH_LAYOUT_20261218 ── its own column; ── FLEET_FEED_SCROLL_20261218 ── no Today column\n'),
                             ('                   f\'<td class="tot" data-col="booked">{money(total_booked)}</td><td></td></tr>\')\n'
                              '        head = "".join(f"<th>{e(c)}</th>" for c in cols)\n'
                              '        grid = (f\'<div class="box"><h4>MACHINES × STRATEGIES · MTM TODAY <a href="/day">Day summary →</a></h4>\'\n'
                              '                f\'<div class="mx"><table><tr><th>Machine</th>{head}<th>MTM today</th><th class="bk" title="Closed trades after '
                              'charges: the actual P&amp;L of the day so far">Booked after charges</th><th>Today</th></tr>{"".join(trs)}</table></div>\'\n',
                              '                   f\'<td class="tot" data-col="booked">{money(total_booked)}</td></tr>\')\n'
                              '        head = "".join(f"<th>{e(c)}</th>" for c in cols)\n'
                              '        grid = (f\'<div class="box"><h4>MACHINES × STRATEGIES · MTM TODAY <a href="/day">Day summary →</a></h4>\'\n'
                              '                f\'<div class="mx"><table><tr><th>Machine</th>{head}<th>MTM today</th><th class="bk" title="Closed trades after '
                              'charges: the actual P&amp;L of the day so far">Booked after charges</th></tr>{"".join(trs)}</table></div>\'\n')],
 'monitor_server/test_monitor_server.py': [('      and re.search(r\'<th>MTM today</th><th class="bk" title="[^"]+">Booked after charges</th><th>Today</th>\', '
                                            '_mx) is not None\n'
                                            '      and _bk == ["—", "+₹3,090", "+₹3,000", "+₹6,090"] and "<small>booked" not in _mx\n'
                                            '      and "@media (max-width:1100px){.side.fl{grid-template-columns:1fr}}" in pages.CSS,\n'
                                            '      (_o0, _bk, "NEEDS ATTENTION" in h_att))\n',
                                            '      and re.search(r\'<th>MTM today</th><th class="bk" title="[^"]+">Booked after charges</th></tr>\', _mx) is '
                                            'not None   # FLEET_FEED_SCROLL_20261218: no Today column\n'
                                            '      and _bk == ["—", "+₹3,090", "+₹3,000", "+₹6,090"] and "<small>booked" not in _mx\n'
                                            '      and "@media (max-width:1100px){.side.fl{grid-template-columns:1fr}" in pages.CSS,   # '
                                            'FLEET_FEED_SCROLL_20261218: the rule also caps the feed\n'
                                            '      (_o0, _bk, "NEEDS ATTENTION" in h_att))\n'
                                            '# ── FLEET_FEED_SCROLL_20261218 ── (TD-301) no Today column; the live feed scrolls on its own and keeps its '
                                            'place\n'
                                            '_heads = re.findall(r"<th[^>]*>(.*?)</th>", _mx)\n'
                                            "_rows = re.findall(r'<tr[^>]*>(.*?)</tr>', _mx, re.S)\n"
                                            '_feed = h0[h0.index("LIVE FEED"):]\n'
                                            'check("TC-MONSRV-0188 the machines table has no Today column (the last column is Booked after charges, every row '
                                            'has "\n'
                                            '      "as many cells as the header, no line drawn in the table); the Fleet page\'s live feed box is as tall as '
                                            'the left "\n'
                                            '      "column and its list scrolls on its own with the bar hidden until hovered; on a narrow screen the list is '
                                            'capped "\n'
                                            '      "instead; the live refresh puts a scrolled list back where it was",\n'
                                            '      _heads[-1] == "Booked after charges" and "Today" not in _heads and "<svg" not in _mx\n'
                                            '      and all(len(re.findall(r"<t[dh][ >]", r)) == len(_heads) for r in _rows if "<t" in r)\n'
                                            '      and \'<div class="feed" data-keep-scroll="feed">\' in _feed\n'
                                            '      and ".side.fl>.box>.feed{flex:1 1 '
                                            '0;min-height:0;contain:size;overflow-y:auto;scrollbar-width:thin;scrollbar-color:transparent transparent}" in '
                                            'pages.CSS\n'
                                            '      and ".side.fl>.box>.feed:hover" in pages.CSS\n'
                                            '      and ".side.fl>.box>.feed{contain:none;max-height:480px}" in pages.CSS\n'
                                            '      and "ks=kept();m.innerHTML=t;" in pages.APP_JS and "rekeep(ks);" in pages.APP_JS\n'
                                            '      and "[data-keep-scroll]" in pages.APP_JS,\n'
                                            '      (_heads, [len(re.findall(r"<t[dh][ >]", r)) for r in _rows]))\n')]}
NEW = {}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_fleet_feed_scroll.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["monitor_server", "frontend/scripts/test_fleet_page.mjs", "frontend/scripts/test_fleet_views.mjs", "frontend/scripts/test_fleet_sounds.mjs"]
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
    home = tempfile.mkdtemp(prefix="fleet_feed_scroll_")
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
