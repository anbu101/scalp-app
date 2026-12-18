#!/usr/bin/env python3
# apply_fleet_dash_layout.py — fence FLEET_DASH_LAYOUT_20261218 (TD-300)
# 18 Dec 2026, asked by Anbu after seeing the new Fleet top (TD-294 app, TD-296 website): "doesnt look neat/organised
# in both app and web" — show the important details on the first screen, make the MTM section as wide as the machines
# table with the Live Feed back at the upper right, put the big number, Closed / Open / From high and the tickers in one
# row with the chart under them across the section, make the app's machines section the website's table, and add a
# "Booked after charges" column to it.
#
# Website (goes live with ./monitor_server/deploy-monitor.command):
#   edit  monitor_server/pages.py            fleet_page: the top, Needs attention and the table in the left column, the
#                                             live feed beside all of it; hero_html: one row, chips, the chart across
#                                             (900 x 170), a thin strip, no "Dashed:" note; the table gets the
#                                             Booked after charges column (per machine and the fleet's sum)
# App (ships with the next app release):
#   edit  frontend/src/pages/Fleet.jsx       the same layout; the website's Machines x strategies table (MachinesTable)
#                                             in place of the machine cards and "Fleet by strategy" (a phone keeps them)
#   edit  frontend/src/pages/FleetHero.jsx   the top in a panel: one row, chips, the chart across (170 high), thin strip
#   edit  frontend/src/components/calm/CalmChart.jsx   optional note={false} (the Dashboard's own chart is unchanged)
#   edit  frontend/src/components/calm/CalmHero.jsx    IndexChips: optional dense (smaller tickers; the Dashboard's are unchanged)
# Tests: monitor_server/test_monitor_server.py TC-MONSRV-0187 (and 0185 no longer expects the "Dashed:" note);
#        frontend/scripts/test_fleet_views.mjs TC-FLEETAPP-0049 (and 0024 opens a machine by its name: no Details button).
# Run: python3 apply_fleet_dash_layout.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "FLEET_DASH_LAYOUT_20261218"
PARENTS = {'frontend/scripts/test_fleet_views.mjs': 'FLEET_HERO_20261218',
 'frontend/src/components/calm/CalmChart.jsx': 'FLEET_HERO_20261218',
 'frontend/src/components/calm/CalmHero.jsx': 'FLEET_HERO_20261218',
 'frontend/src/pages/Fleet.jsx': 'FLEET_HERO_20261218',
 'frontend/src/pages/FleetHero.jsx': 'FLEET_HERO_20261218',
 'monitor_server/pages.py': 'FLEET_WEB_HERO_20261218',
 'monitor_server/test_monitor_server.py': 'FLEET_WEB_HERO_20261218'}
EDITS = {'frontend/scripts/test_fleet_views.mjs': [('  + "Today goes back; the dashboard\'s Details, Timeline and alert count open the app\'s pages", async () => {\n',
                                            '  + "Today goes back; the dashboard\'s machine name, Timeline and alert count open the app\'s pages", async () => '
                                            '{\n'),
                                           ('  await until(() => byText(p.el, "button", "Details →"), "the dashboard");\n'
                                            '  ok(p.where() === "/fleet", `address ${p.where()}`);\n'
                                            '  await until(() => byText(p.el, \'[role="tab"]\', "Alerts").textContent.includes("3"), "the dashboard\'s count '
                                            'on the Alerts tab");\n'
                                            '  click(byText(p.el, "button", "Details →"));\n',
                                            '  const first = () => p.el.querySelector(\'[data-testid="fleet-machine"] button\');   // ── '
                                            "FLEET_DASH_LAYOUT_20261218 ── the machine's name opens it (the table has no Details button)\n"
                                            '  await until(() => first(), "the dashboard");\n'
                                            '  ok(p.where() === "/fleet", `address ${p.where()}`);\n'
                                            '  await until(() => byText(p.el, \'[role="tab"]\', "Alerts").textContent.includes("3"), "the dashboard\'s count '
                                            'on the Alerts tab");\n'
                                            '  click(first());\n'),
                                           ('\nconsole.log(`\\n${pass} passed, ${fail} failed`);\n',
                                            '\n'
                                            "// ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) the dashboard laid out as the website's "
                                            '─────────────────────────────────────\n'
                                            'await tc("TC-FLEETAPP-0049", "The dashboard is laid out as the website\'s: the top, then the website\'s Machines '
                                            '× strategies table "\n'
                                            '  + "(a cell per strategy, MTM today, Booked after charges, the fleet\'s sums in the last row; machine texts '
                                            'plain) in the left "\n'
                                            '  + "column and the live feed beside it; the big number, Closed / Open / From high and the tickers share one row; '
                                            'a machine\'s "\n'
                                            '  + "name opens it; on a phone the machines are cards", async () => {\n'
                                            '  localStorage.clear();\n'
                                            '  const ms = [\n'
                                            '    { ...heroMachine("K/1 ?", "Ravi <b>", [[600, 500], [602, -2000]], -2000), booked: -3090.5,\n'
                                            '      strategies: [{ name: "Velvet", mtm: -2500, in_trade: true, closed_trades: 3, open_legs: 2 }, { name: '
                                            '"Icefield", mtm: 500, in_trade: false, closed_trades: 1, open_legs: 0 }] },\n'
                                            '    { ...heroMachine("K-2", "Anbu", [[600, 500.5], [602, -2791.5]], -2791.5), booked: 1200,\n'
                                            '      strategies: [{ name: "Velvet", mtm: -2791.5, in_trade: false, closed_trades: 2, open_legs: 0 }] },\n'
                                            '    heroMachine("K-3", "Idle", [], null)];\n'
                                            '  const data = heroData({ mtm: -4791.5, realised: 6090.5, unrealised: -10882, booked: -1890.5 }, ms, fleetLine);\n'
                                            '  data.data.strategies = [{ name: "Velvet", machines: 2, mtm: -5291.5 }, { name: "Icefield", machines: 1, mtm: '
                                            '500 }];\n'
                                            '  ROUTES = { data, [IDX]: idxAnswer };\n'
                                            '  const p = fresh("/fleet");\n'
                                            '  await until(() => p.el.querySelector(\'[data-testid="fleet-matrix"]\') && '
                                            'p.el.querySelector(\'[data-testid="calm-index-chips"] [data-index]\'), "the table and the tickers");\n'
                                            '  const cols = p.el.querySelector(\'[data-testid="fleet-columns"]\');\n'
                                            '  ok(cols.children.length === 2 && cols.children[0].querySelector(\'[data-testid="fleet-hero"]\') && '
                                            'cols.children[0].querySelector(\'[data-testid="fleet-matrix"]\')\n'
                                            '    && cols.children[1].getAttribute("data-testid") === "fleet-feed", "the top and the table are not one column '
                                            'with the feed beside it");\n'
                                            '  const row = p.el.querySelector(\'[data-testid="fleet-hero-row"]\');\n'
                                            '  ok(row.querySelector(\'[data-testid="fleet-hero-figure"]\') && '
                                            'row.querySelector(\'[data-testid="fleet-hero-split"]\')\n'
                                            '    && row.querySelector(\'[data-testid="calm-index-chips"]\'), "the number, the split and the tickers are not '
                                            'one row");\n'
                                            '  ok(!p.el.textContent.includes("Dashed:"), "the Dashed note is still drawn");\n'
                                            '  const heads = [...p.el.querySelectorAll(\'[data-testid="fleet-matrix"] th\')].map((x) => x.textContent);\n'
                                            '  ok(heads.join("|") === "Machine|Velvet|Icefield|MTM today|Booked after charges|Today", `columns '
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
                                            '${total.join("|")}`);\n'
                                            '  click(p.el.querySelector(\'[data-testid="fleet-machine"] button\'));\n'
                                            '  await until(() => p.where() === "/fleet?v=machine&key=K%2F1+%3F", `address ${p.where()}`);\n'
                                            '  p.unmount();\n'
                                            '  const q = fresh("/fleet", 390);\n'
                                            '  await until(() => hero(q.el), "the phone page");\n'
                                            '  ok(!q.el.querySelector(\'[data-testid="fleet-matrix"]\') && '
                                            'q.el.querySelectorAll(\'[data-testid="fleet-machine"]\').length === 3\n'
                                            '    && q.el.querySelector(\'[data-testid="fleet-strategies"]\'), "a phone does not show the machine cards");\n'
                                            '  q.unmount();\n'
                                            '});\n'
                                            '\n'
                                            'console.log(`\\n${pass} passed, ${fail} failed`);\n')],
 'frontend/src/components/calm/CalmChart.jsx': [('export default function CalmChart({ lines, overlays = [], nowMin, height = 220, compact = false }) {\n',
                                                 'export default function CalmChart({ lines, overlays = [], nowMin, height = 220, compact = false, note = true '
                                                 '}) {   // ── FLEET_DASH_LAYOUT_20261218 ── note={false}: no "Dashed: …" line (the Fleet page\'s low '
                                                 'chart)\n'),
                                                ('      {ovs.length > 0 && !compact && (\n', '      {ovs.length > 0 && !compact && note && (\n')],
 'frontend/src/components/calm/CalmHero.jsx': [('export function IndexChips({ market, on, toggle, compact, start = false, under = false }) {   // ── '
                                                "FLEET_HERO_20261218 ── exported: the Fleet page's top uses the same tickers   // ── INDEX_LEFT_20261118 ── "
                                                'start: left-align (pre-open hero)\n'
                                                '  return (\n'
                                                '    <div role="group" aria-label="Show an index on the chart" data-testid="calm-index-chips" '
                                                'data-place={under ? "under" : undefined}\n'
                                                '      style={{ display: "flex", gap: SP.sm, flexWrap: "wrap", justifyContent: compact || start || under ? '
                                                '"flex-start" : "flex-end", minWidth: 0, maxWidth: "100%" }}>\n',
                                                'export function IndexChips({ market, on, toggle, compact, start = false, under = false, dense = false }) {   '
                                                "// ── FLEET_DASH_LAYOUT_20261218 ── dense: the Fleet page's one-row top (smaller chips, no swatch)\n"
                                                "  //   // ── FLEET_HERO_20261218 ── exported: the Fleet page's top uses the same tickers   // ── "
                                                'INDEX_LEFT_20261118 ── start: left-align (pre-open hero)\n'
                                                '  return (\n'
                                                '    <div role="group" aria-label="Show an index on the chart" data-testid="calm-index-chips" '
                                                'data-place={under ? "under" : undefined}\n'
                                                '      style={{ display: "flex", gap: dense ? 6 : SP.sm, flexWrap: "wrap", justifyContent: compact || start || '
                                                'under ? "flex-start" : "flex-end", minWidth: 0, maxWidth: "100%" }}>\n'),
                                               ('            style={{ display: "inline-flex", alignItems: "center", gap: under ? 6 : SP.sm, flexShrink: 0, '
                                                'minHeight: 36, cursor: "pointer", font: "inherit",\n'
                                                '              ...T.meta, fontSize: 13, color: C.ink, borderRadius: RADIUS.pill, padding: `${SP.xs + 2}px '
                                                '${under ? SP.lg : SP.md + 2}px`,\n'
                                                '              background: sel ? C.surface : "transparent", border: `1px solid ${C.line}` }}>   {/* ── '
                                                'SELECT_ACCENT_20261117 ──   ── DASH_TIDY_20261126 ── selected = filled, no accent outline */}\n'
                                                '            {!under && <span aria-hidden="true" style={{ width: 14, borderTop: `2px dashed ${sel ? '
                                                'INDEX_COLOR[k] : C.muted}` }} />}\n',
                                                '            style={{ display: "inline-flex", alignItems: "center", gap: under || dense ? 6 : SP.sm, '
                                                'flexShrink: 0, minHeight: dense ? 30 : 36, cursor: "pointer", font: "inherit",\n'
                                                '              ...T.meta, fontSize: dense ? 12.5 : 13, color: C.ink, borderRadius: RADIUS.pill, padding: dense '
                                                '? `${SP.xs}px ${SP.sm + 2}px` : `${SP.xs + 2}px ${under ? SP.lg : SP.md + 2}px`,\n'
                                                '              background: sel ? C.surface : "transparent", border: `1px solid ${dense && sel ? INDEX_COLOR[k] '
                                                ': C.line}` }}>   {/* ── SELECT_ACCENT_20261117 ──   ── DASH_TIDY_20261126 ── selected = filled, no accent '
                                                'outline */}\n'
                                                '            {!under && !dense && <span aria-hidden="true" style={{ width: 14, borderTop: `2px dashed ${sel ? '
                                                'INDEX_COLOR[k] : C.muted}` }} />}\n')],
 'frontend/src/pages/Fleet.jsx': [(' * request) and the four other figures in a strip under it. The five boxes are gone.\n'
                                   " * ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) and, in the app too, the website's Machine page (a card's Details),\n",
                                   ' * request) and the four other figures in a strip under it. The five boxes are gone.\n'
                                   " * ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) laid out as the website's Fleet page: the top, Needs attention and the\n"
                                   ' * website\'s "Machines × strategies · MTM today" table (with a Booked after charges column) in the left column, the\n'
                                   ' * live feed beside all of it from the top. On a phone the table is the machine cards, as on the website.\n'
                                   " * ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) and, in the app too, the website's Machine page (a card's Details),\n"),
                                  ('\n'
                                   'function DashboardView({ ctx }) {   // ── FLEET_APP_VIEWS_20261216 ── was Dashboard({ d, view, … }); now loads its own '
                                   'data\n',
                                   '\n'
                                   '/* ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) the website\'s "Machines × strategies · MTM today" table (pages.fleet_page):\n'
                                   " * a row per machine, a cell per strategy tinted by how much it made or lost (pages._heat's steps), the machine's MTM,\n"
                                   " * its Booked after charges (closed trades minus charges: the day's actual P&L so far) and its line; the fleet's sums\n"
                                   ' * in the last row. Texts from machines are plain text. */\n'
                                   'export function heat(v) {\n'
                                   '  const x = Number(v) || 0, a = Math.abs(x);\n'
                                   '  if (Math.round(x) === 0) return colors.bg.tertiary;\n'
                                   '  const lvl = a < 1000 ? 0 : a < 3000 ? 1 : a < 7000 ? 2 : 3;\n'
                                   '  return x > 0 ? alpha(colors.success, [10, 18, 28, 42][lvl]) : alpha(colors.danger, [12, 22, 34, 50][lvl]);\n'
                                   '}\n'
                                   'function MachinesTable({ d, go }) {\n'
                                   '  const t = d.totals || {};\n'
                                   '  const cols = (d.strategies || []).map((s) => s.name);\n'
                                   '  const th = { ...small, fontWeight: 500, textAlign: "right", padding: "4px 7px", whiteSpace: "nowrap", verticalAlign: '
                                   '"bottom" };\n'
                                   '  const td = { padding: "7px 7px", borderRadius: 9, textAlign: "right", whiteSpace: "nowrap", verticalAlign: "middle", '
                                   'fontSize: 14,\n'
                                   '    fontVariantNumeric: "tabular-nums", color: colors.text.primary };\n'
                                   '  const sub = { display: "block", fontSize: 11, fontWeight: 400, color: colors.text.secondary, whiteSpace: "nowrap" };\n'
                                   '  const tot = { ...td, fontWeight: 700, fontSize: 15 };\n'
                                   '  const money = (v, has = true) => (has ? <span style={{ color: pnlColor(v) }}>{inr(v)}</span> : "—");\n'
                                   '  const fleetTd = { ...td, borderTop: `1px solid ${colors.border.light}`, borderRadius: 0, color: colors.text.secondary '
                                   '};\n'
                                   '  return (\n'
                                   '    <div style={{ ...box, padding: spacing.md }} data-testid="fleet-matrix">\n'
                                   '      <div style={h4}><span>Machines × strategies · MTM today</span>\n'
                                   '        <button type="button" style={{ ...linkBtn, padding: "2px 8px", fontSize: 11 }} onClick={() => go("day")}>Day '
                                   'summary →</button></div>\n'
                                   '      <div style={{ overflowX: "auto" }}>\n'
                                   '        <table style={{ borderCollapse: "separate", borderSpacing: 3, width: "100%" }}>\n'
                                   '          <thead><tr>\n'
                                   '            <th style={{ ...th, textAlign: "left" }}>Machine</th>\n'
                                   '            {cols.map((c) => <th key={c} style={th}>{c}</th>)}\n'
                                   '            <th style={th}>MTM today</th>\n'
                                   '            <th style={{ ...th, whiteSpace: "normal", lineHeight: 1.25, minWidth: 84 }} title="Closed trades after '
                                   'charges: the actual P&L of the day so far">Booked after charges</th>\n'
                                   '            <th style={th}>Today</th>\n'
                                   '          </tr></thead>\n'
                                   '          <tbody>\n'
                                   '            {d.machines.map((m) => {\n'
                                   '              const sc = STATUS_COLOR[m.status] || colors.text.muted;\n'
                                   '              const by = Object.fromEntries((m.strategies || []).map((s) => [s.name, s]));\n'
                                   '              const line = [`v${m.version || "?"}`, m.updated_at ? `updated ${ago(m.updated_at, d.now)}` : "no report '
                                   'yet",\n'
                                   '                m.kite?.state === "ok" ? "Kite ✓" : null].filter(Boolean).join(" · ");\n'
                                   '              return (\n'
                                   '                <tr key={m.key} data-testid="fleet-machine">\n'
                                   '                  <td style={{ ...td, textAlign: "left" }}>\n'
                                   '                    <span style={{ display: "inline-block", width: 9, height: 9, borderRadius: "50%", background: sc, '
                                   'marginRight: 8,\n'
                                   '                      boxShadow: m.status === "ok" ? `0 0 6px ${alpha(sc, 60)}` : "none" }} title={m.status_text} />\n'
                                   '                    <button type="button" onClick={() => go("machine", { key: m.key })} title="Open this machine\'s '
                                   'positions"\n'
                                   '                      style={{ background: "transparent", border: 0, padding: 0, cursor: "pointer", font: "inherit", '
                                   'fontSize: 15, fontWeight: 650,\n'
                                   '                        color: colors.text.primary }}>{m.label}</button>\n'
                                   '                    {m.status !== "ok" && <span style={tag(m.status === "bad" ? colors.danger : '
                                   'colors.warning)}>{m.status_text}</span>}\n'
                                   '                    {m.update_to && <span style={tag(colors.warning)} title={`runs v${m.version}; Min App Ver is '
                                   'v${m.update_to}`}>Update available · v{m.update_to}</span>}\n'
                                   '                    {m.unacked > 0 && <span style={tag(colors.danger)}>{m.unacked} alert{m.unacked === 1 ? "" : '
                                   '"s"}</span>}\n'
                                   '                    <KiteTag kite={m.kite} />\n'
                                   '                    {m.error && <span style={tag(colors.warning)}>numbers not built</span>}\n'
                                   '                    <span style={{ ...sub, color: colors.text.muted, whiteSpace: "normal" }}>{line}</span>\n'
                                   '                  </td>\n'
                                   '                  {cols.map((c) => {\n'
                                   '                    const s = by[c];\n'
                                   '                    if (!s) return <td key={c} style={{ ...td, color: colors.border.light }}>·</td>;\n'
                                   '                    return (\n'
                                   '                      <td key={c} style={{ ...td, background: heat(s.mtm) }}>\n'
                                   '                        {inr(s.mtm)}{s.in_trade && <span style={{ color: colors.success, marginLeft: 4 }} title="in a '
                                   'trade now">●</span>}\n'
                                   '                        <span style={sub}>{s.closed_trades} tr{s.open_legs ? ` · ${s.open_legs} legs open` : ""}</span>\n'
                                   '                      </td>\n'
                                   '                    );\n'
                                   '                  })}\n'
                                   '                  <td style={tot}>{money(m.mtm, m.has_numbers)}</td>\n'
                                   '                  <td style={tot} data-col="booked">{money(m.booked, m.has_numbers)}</td>\n'
                                   '                  <td style={{ ...td, padding: "0 2px" }}><Spark points={m.series} width={80} height={28} fill={false} '
                                   '/></td>\n'
                                   '                </tr>\n'
                                   '              );\n'
                                   '            })}\n'
                                   '            <tr data-testid="fleet-matrix-total">\n'
                                   '              <td style={{ ...fleetTd, textAlign: "left" }}>Fleet</td>\n'
                                   '              {(d.strategies || []).map((s) => (\n'
                                   '                <td key={s.name} style={fleetTd}><b style={{ color: pnlColor(s.mtm) }}>{inr(s.mtm)}</b><span '
                                   'style={sub}>{s.machines} mach.</span></td>\n'
                                   '              ))}\n'
                                   '              <td style={{ ...fleetTd, fontWeight: 700, fontSize: 15 }}>{money(t.mtm)}</td>\n'
                                   '              <td style={{ ...fleetTd, fontWeight: 700, fontSize: 15 }} data-col="booked">{money(t.booked)}</td>\n'
                                   '              <td style={fleetTd} />\n'
                                   '            </tr>\n'
                                   '          </tbody>\n'
                                   '        </table>\n'
                                   '      </div>\n'
                                   '      <div style={{ ...small, display: "flex", flexWrap: "wrap", gap: spacing.md, marginTop: spacing.sm, alignItems: '
                                   '"center" }}>\n'
                                   '        <span><i style={{ display: "inline-block", width: 14, height: 9, borderRadius: 2, background: heat(5000), '
                                   'marginRight: 5 }} />profit</span>\n'
                                   '        <span><i style={{ display: "inline-block", width: 14, height: 9, borderRadius: 2, background: heat(-5000), '
                                   'marginRight: 5 }} />loss</span>\n'
                                   '        <span><b style={{ color: colors.success }}>●</b> in a trade now</span>\n'
                                   '        <span>· = not traded today</span>\n'
                                   '        <span>Click a machine for its positions</span>\n'
                                   '      </div>\n'
                                   '    </div>\n'
                                   '  );\n'
                                   '}\n'
                                   '\n'
                                   'function DashboardView({ ctx }) {   // ── FLEET_APP_VIEWS_20261216 ── was Dashboard({ d, view, … }); now loads its own '
                                   'data\n'),
                                  ('      <FleetHero d={d} isMobile={isMobile} go={go} onlineSub={onlineSub} />   {/* ── FLEET_HERO_20261218 ── (TD-294) */}\n'
                                   '\n'
                                   '      {att.length > 0 && (\n'
                                   '        <div style={{ ...box, marginTop: spacing.md, borderColor: alpha(colors.danger, 40) }} '
                                   'data-testid="fleet-attention">\n'
                                   '          <div style={h4}><span>Needs attention · {att.length + (d.attention_more || 0)}</span></div>\n'
                                   '          {att.map((a, i) => (\n'
                                   '            <div key={`${a.kind}-${a.alert_id ?? a.key}-${i}`} style={{ display: "flex", alignItems: "center", gap: '
                                   'spacing.sm,\n'
                                   '              padding: "7px 0", borderTop: i ? `1px solid ${colors.border.dark}` : "none", fontSize: 13 }}>\n'
                                   '              <span style={{ width: 22, textAlign: "center" }}>{a.icon}</span>\n'
                                   '              <span style={{ flex: 1, color: colors.text.secondary, minWidth: 0 }}>\n'
                                   '                <b style={{ color: colors.text.primary }}>{a.machine}{a.codename ? ` · ${a.codename}` : ""}</b> — '
                                   '{a.text}\n'
                                   '              </span>\n'
                                   '              <span style={{ ...small, ...mono }}>{a.ts ? hm(a.ts) : ""}</span>\n'
                                   '              <button type="button" style={linkBtn} onClick={() => (a.alert_id\n'
                                   '                ? go("alerts", { device: a.key, unacked: "1", days: "7" })\n'
                                   '                : go("machine", { key: a.key }))}>Open →</button>\n'
                                   '            </div>\n'
                                   '          ))}\n'
                                   '          {d.attention_more > 0 && (\n'
                                   '            <div style={{ marginTop: spacing.sm }}>\n'
                                   '              <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.primary }}\n'
                                   '                onClick={() => go("alerts", { unacked: "1", days: "7" })}>\n'
                                   '                +{d.attention_more} more unacknowledged → Alerts</button>\n'
                                   '            </div>\n'
                                   '          )}\n'
                                   '        </div>\n'
                                   '      )}\n'
                                   '\n'
                                   '      <div style={{ display: "grid", gap: spacing.md, marginTop: spacing.md, alignItems: "start",\n'
                                   '        gridTemplateColumns: isMobile ? "1fr" : "minmax(0, 2fr) minmax(280px, 1fr)" }}>\n'
                                   '        <div>\n'
                                   '          <div style={{ ...h4, marginTop: 4 }}><span>Machines · MTM today</span></div>\n'
                                   '          {(d.machines || []).length === 0\n'
                                   '            ? <div style={{ ...box, ...small }}>No machine is in the fleet yet.</div>\n'
                                   '            : <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: isMobile ? "1fr" : "repeat(auto-fill, '
                                   'minmax(380px, 1fr))" }}>\n'
                                   '                {d.machines.map((m) => <MachineCard key={m.key} m={m} now={d.now} go={go} />)}\n'
                                   '              </div>}\n'
                                   '          {(d.strategies || []).length > 0 && (\n'
                                   '            <div style={{ ...box, marginTop: spacing.md, padding: spacing.md }} data-testid="fleet-strategies">\n',
                                   "      {/* ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) the website's layout: the top, Needs attention and the table in the "
                                   'left\n'
                                   '          column; the live feed beside all of it, from the top */}\n'
                                   '      <div style={{ display: "grid", gap: spacing.md, alignItems: "stretch",\n'
                                   '        gridTemplateColumns: isMobile ? "1fr" : "minmax(0, 3fr) minmax(260px, 1fr)" }} data-testid="fleet-columns">\n'
                                   '        <div style={{ display: "flex", flexDirection: "column", gap: spacing.md, minWidth: 0 }}>\n'
                                   '          <FleetHero d={d} isMobile={isMobile} go={go} onlineSub={onlineSub} />   {/* ── FLEET_HERO_20261218 ── (TD-294) '
                                   '*/}\n'
                                   '\n'
                                   '          {att.length > 0 && (\n'
                                   '            <div style={{ ...box, borderColor: alpha(colors.danger, 40) }} data-testid="fleet-attention">\n'
                                   '              <div style={h4}><span>Needs attention · {att.length + (d.attention_more || 0)}</span></div>\n'
                                   '              {att.map((a, i) => (\n'
                                   '                <div key={`${a.kind}-${a.alert_id ?? a.key}-${i}`} style={{ display: "flex", alignItems: "center", gap: '
                                   'spacing.sm,\n'
                                   '                  padding: "7px 0", borderTop: i ? `1px solid ${colors.border.dark}` : "none", fontSize: 13 }}>\n'
                                   '                  <span style={{ width: 22, textAlign: "center" }}>{a.icon}</span>\n'
                                   '                  <span style={{ flex: 1, color: colors.text.secondary, minWidth: 0 }}>\n'
                                   '                    <b style={{ color: colors.text.primary }}>{a.machine}{a.codename ? ` · ${a.codename}` : ""}</b> — '
                                   '{a.text}\n'
                                   '                  </span>\n'
                                   '                  <span style={{ ...small, ...mono }}>{a.ts ? hm(a.ts) : ""}</span>\n'
                                   '                  <button type="button" style={linkBtn} onClick={() => (a.alert_id\n'
                                   '                    ? go("alerts", { device: a.key, unacked: "1", days: "7" })\n'
                                   '                    : go("machine", { key: a.key }))}>Open →</button>\n'
                                   '                </div>\n'
                                   '              ))}\n'
                                   '              {d.attention_more > 0 && (\n'
                                   '                <div style={{ marginTop: spacing.sm }}>\n'
                                   '                  <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.primary }}\n'
                                   '                    onClick={() => go("alerts", { unacked: "1", days: "7" })}>\n'
                                   '                    +{d.attention_more} more unacknowledged → Alerts</button>\n'
                                   '                </div>\n'
                                   '              )}\n'
                                   '            </div>\n'
                                   '          )}\n'
                                   '\n'
                                   '          {(d.machines || []).length === 0\n'
                                   '            ? <div style={{ ...box, ...small }}>No machine is in the fleet yet.</div>\n'
                                   '            : !isMobile ? <MachinesTable d={d} go={go} />\n'
                                   '            : <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: "1fr" }}>\n'
                                   '                {d.machines.map((m) => <MachineCard key={m.key} m={m} now={d.now} go={go} />)}\n'
                                   '              </div>}\n'
                                   '          {isMobile && (d.strategies || []).length > 0 && (\n'
                                   '            <div style={{ ...box, padding: spacing.md }} data-testid="fleet-strategies">\n')],
 'frontend/src/pages/FleetHero.jsx': [(" * plus the app's own index line (useIndexPaths → /api/fleet/indices on the app's backend, as on the Dashboard).\n"
                                       ' * Nothing here calls the Fleet Monitor itself. Closed / Open need totals.realised / totals.unrealised\n',
                                       " * plus the app's own index line (useIndexPaths → /api/fleet/indices on the app's backend, as on the Dashboard).\n"
                                       " * ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) laid out as the website's top now, in a panel as wide as the machines "
                                       'table:\n'
                                       ' * one row (the big number, Closed / Open / From high, the tickers), the machine chips, then the chart across the\n'
                                       " * panel's whole width, low enough that the table under it is on the first screen; the four figures in a thin strip.\n"
                                       ' * Nothing here calls the Fleet Monitor itself. Closed / Open need totals.realised / totals.unrealised\n'),
                                      ('import { inr, hm, mono } from "./fleetKit";\n', 'import { inr, hm, mono, box } from "./fleetKit";\n'),
                                      ('  const size = compact ? 15 : 17;\n', '  const size = compact ? 14 : 17;\n'),
                                      ('      style={{ display: "flex", gap: SP.sm, flexWrap: "wrap", alignItems: "center", justifyContent: compact ? '
                                       '"flex-start" : "flex-end", minWidth: 0 }}>\n',
                                       '      style={{ display: "flex", gap: SP.sm, flexWrap: "wrap", alignItems: "center", justifyContent: "flex-start", '
                                       'minWidth: 0 }}>\n'),
                                      ('            style={{ display: "inline-flex", alignItems: "center", gap: 6, minHeight: 36, maxWidth: "100%", cursor: '
                                       'none ? "default" : "pointer", font: "inherit",\n'
                                       '              ...T.meta, fontSize: 13, color: C.ink, borderRadius: 999, padding: `${SP.xs + 2}px ${SP.md + 2}px`, '
                                       'opacity: none ? 0.5 : 1,\n',
                                       '            style={{ display: "inline-flex", alignItems: "center", gap: 6, minHeight: 30, maxWidth: "100%", cursor: '
                                       'none ? "default" : "pointer", font: "inherit",\n'
                                       '              ...T.meta, fontSize: 13, color: C.ink, borderRadius: 999, padding: `${SP.xs}px ${SP.md + 2}px`, opacity: '
                                       'none ? 0.5 : 1,\n'),
                                      ('      style={{ flex: compact ? "1 1 40%" : "1 1 180px", minWidth: 0, textAlign: "left", font: "inherit", color: '
                                       '"inherit", background: "transparent",\n'
                                       '        border: 0, borderLeft: first ? "1px solid transparent" : `1px solid ${C.line}`, borderRadius: 0, margin: 0,\n'
                                       '        padding: `2px ${SP.md}px 2px ${SP.lg}px`, cursor: onClick ? "pointer" : undefined }}>\n'
                                       '      <div style={{ fontSize: 11, fontWeight: 500, lineHeight: 1.3, letterSpacing: "0.5px", textTransform: '
                                       '"uppercase", color: C.muted }}>{label}</div>\n'
                                       '      <div style={{ ...mono, fontSize: 20, fontWeight: 700, marginTop: 4, whiteSpace: "nowrap", color: valueColor || '
                                       'C.ink }}>{value}</div>\n'
                                       '      {sub && <div style={{ ...T.meta, color: C.muted, marginTop: 2, overflow: "hidden", textOverflow: "ellipsis", '
                                       'whiteSpace: "nowrap" }}>{sub}</div>}\n',
                                       '      style={{ flex: compact ? "1 1 40%" : "1 1 150px", minWidth: 0, textAlign: "left", font: "inherit", color: '
                                       '"inherit", background: "transparent",\n'
                                       '        border: 0, borderLeft: first ? "1px solid transparent" : `1px solid ${C.line}`, borderRadius: 0, margin: 0,\n'
                                       '        padding: `0 ${SP.md}px 0 ${SP.lg}px`, cursor: onClick ? "pointer" : undefined }}>\n'
                                       '      <div style={{ fontSize: 11, fontWeight: 500, lineHeight: 1.3, letterSpacing: "0.5px", textTransform: '
                                       '"uppercase", color: C.muted }}>{label}</div>\n'
                                       '      <div style={{ display: "flex", flexWrap: compact ? "wrap" : "nowrap", alignItems: "baseline", columnGap: SP.sm, '
                                       'minWidth: 0 }}>\n'
                                       '        <span style={{ ...mono, fontSize: 17, fontWeight: 700, whiteSpace: "nowrap", color: valueColor || C.ink '
                                       '}}>{value}</span>\n'
                                       '        {sub && <span style={{ ...T.meta, color: C.muted, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", '
                                       'whiteSpace: "nowrap" }}>{sub}</span>}\n'
                                       '      </div>\n'),
                                      ('  const bigStyle = compact ? T.heroSm : { ...T.hero, fontSize: 80, lineHeight: "84px" };\n'
                                       '  const n = t.machines ?? machines.length;\n'
                                       '\n'
                                       '  return (\n'
                                       '    <div data-testid="fleet-hero" style={{ display: "flex", flexDirection: "column", gap: compact ? SP.lg : SP.xl, '
                                       'marginBottom: SP.lg }}>\n'
                                       '      <section aria-label="Fleet today" style={{ display: "flex", flexDirection: compact ? "column" : "row", flexWrap: '
                                       '"wrap", rowGap: SP.lg,\n'
                                       '        columnGap: compact ? SP.lg : SP.xxxl }}>\n'
                                       '        <div style={{ alignSelf: compact ? undefined : "flex-start", flex: compact ? "1 1 auto" : "1 1 460px", '
                                       'minWidth: compact ? 0 : 300,\n'
                                       '          maxWidth: compact ? undefined : 620, display: "flex", flexDirection: "column", gap: compact ? SP.md : SP.lg '
                                       '}}>\n'
                                       '          <div>\n'
                                       '            <div style={{ display: "flex", alignItems: "center", gap: SP.sm, ...T.meta, color: C.muted }}>\n'
                                       '              <span style={{ ...T.meta, fontWeight: 600, letterSpacing: "0.06em", color: C.ink, border: `1px solid '
                                       '${C.ink}`, borderRadius: 4, padding: `0 ${SP.xs}px` }}>LIVE</span>\n'
                                       '              <span title="realised + open, before charges">Fleet MTM today · {n === 1 ? "1 machine" : `all ${n} '
                                       'machines`}</span>\n'
                                       '            </div>\n'
                                       '            <div data-testid="fleet-hero-figure" style={{ ...bigStyle, color: tone(mtm ?? 0), whiteSpace: "nowrap" '
                                       '}}>{inr(t.mtm)}</div>\n'
                                       '          </div>\n'
                                       '          <Split realised={t.realised} unrealised={t.unrealised} mtm={t.mtm} peak={fleetPeak(series, t.mtm)} '
                                       'compact={compact} />\n'
                                       '          {!compact && <IndexChips market={market} on={on} toggle={toggleIndex} under />}\n'
                                       '        </div>\n'
                                       '        <div style={{ flex: compact ? "1 1 auto" : "999 1 480px", minWidth: 0, display: "flex", flexDirection: '
                                       '"column", justifyContent: "flex-end", gap: SP.md }}>\n'
                                       '          {compact && <IndexChips market={market} on={on} toggle={toggleIndex} compact />}\n'
                                       '          {canPick && <MachineChips machines={machines} picked={picked} toggle={toggleMachine} compact={compact} />}\n'
                                       '          <CalmChart lines={lines} overlays={overlays} nowMin={nowMin} height={compact ? 120 : 240} compact={compact} '
                                       '/>\n'
                                       '        </div>\n'
                                       '      </section>\n'
                                       '      <div style={{ overflow: "hidden", borderTop: `1px solid ${C.line}` }}>\n'
                                       '        <div data-testid="fleet-hero-strip" style={{ display: "flex", flexWrap: "wrap", rowGap: SP.md, paddingTop: '
                                       'SP.md, marginLeft: -(SP.lg + 1) }}>\n',
                                       '  const bigStyle = compact ? T.heroSm : { ...T.hero, fontSize: 40, lineHeight: "44px" };\n'
                                       '  const n = t.machines ?? machines.length;\n'
                                       '\n'
                                       '  return (\n'
                                       '    <div data-testid="fleet-hero" style={{ ...box, padding: `${SP.md}px ${SP.lg}px`, display: "flex", flexDirection: '
                                       '"column", gap: SP.sm }}>\n'
                                       '      <section aria-label="Fleet today" style={{ display: "flex", flexDirection: "column", gap: SP.sm, minWidth: 0 '
                                       '}}>\n'
                                       '        <div style={{ display: "flex", alignItems: "center", gap: SP.sm, ...T.meta, color: C.muted }}>\n'
                                       '          <span style={{ ...T.meta, fontWeight: 600, letterSpacing: "0.06em", color: C.ink, border: `1px solid '
                                       '${C.ink}`, borderRadius: 4, padding: `0 ${SP.xs}px` }}>LIVE</span>\n'
                                       '          <span title="realised + open, before charges">Fleet MTM today · {n === 1 ? "1 machine" : `all ${n} '
                                       'machines`}</span>\n'
                                       '        </div>\n'
                                       '        <div data-testid="fleet-hero-row" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: '
                                       'SP.md, rowGap: SP.sm, minWidth: 0 }}>\n'
                                       '          <div data-testid="fleet-hero-figure" style={{ ...bigStyle, color: tone(mtm ?? 0), whiteSpace: "nowrap" '
                                       '}}>{inr(t.mtm)}</div>\n'
                                       '          <Split realised={t.realised} unrealised={t.unrealised} mtm={t.mtm} peak={fleetPeak(series, t.mtm)} compact '
                                       '/>\n'
                                       '          <div style={{ marginLeft: compact ? 0 : "auto", minWidth: 0 }}><IndexChips market={market} on={on} '
                                       'toggle={toggleIndex} compact dense={!compact} /></div>\n'
                                       '        </div>\n'
                                       '        {canPick && <MachineChips machines={machines} picked={picked} toggle={toggleMachine} compact={compact} />}\n'
                                       '        <CalmChart lines={lines} overlays={overlays} nowMin={nowMin} height={compact ? 120 : 170} compact={compact} '
                                       'note={false} />\n'
                                       '      </section>\n'
                                       '      <div style={{ overflow: "hidden", borderTop: `1px solid ${C.line}` }}>\n'
                                       '        <div data-testid="fleet-hero-strip" style={{ display: "flex", flexWrap: "wrap", rowGap: SP.sm, paddingTop: '
                                       'SP.sm, marginLeft: -(SP.lg + 1) }}>\n')],
 'monitor_server/pages.py': [('.wh{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px 18px 12px}\n'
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
                              '.wh-ms{justify-content:flex-start}.wh-note{display:none}.ws{flex:1 1 40%}.ws .v{font-size:19px}}\n',
                              '.wh{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 16px 10px}\n'
                              '.mx th{vertical-align:bottom}.mx '
                              'th.bk{white-space:normal;line-height:1.25;min-width:84px}.side.fl{margin-top:0;grid-template-columns:minmax(0,2.6fr) '
                              'minmax(0,1fr)}.side-l{display:flex;flex-direction:column;gap:14px;min-width:0}.side-l .att{margin:0}\n'
                              '.wh{display:flex;flex-direction:column;gap:8px}.wh-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}\n'
                              '.wh-row .wh-ticks{margin-left:auto}\n'
                              '.wh-lab{display:flex;gap:8px;align-items:center;color:var(--dim);font-size:12.5px}\n'
                              '.wh-live{border:1px solid var(--fg);color:var(--fg);border-radius:4px;padding:0 5px;font:700 10.5px '
                              'var(--disp);letter-spacing:.08em}\n'
                              '.wh-big{font-size:42px;line-height:1;font-weight:750;letter-spacing:-1.5px;white-space:nowrap;font-variant-numeric:tabular-nums}\n'
                              '.wh-split{overflow:hidden}.wh-split>div{display:flex;flex-wrap:wrap;align-items:baseline;row-gap:4px;margin-left:-11px;font-size:14px;line-height:24px}\n'
                              '.wh-split '
                              '.p{display:inline-flex;gap:5px;align-items:baseline;white-space:nowrap;margin-left:5px;padding-left:5px;border-left:1px solid '
                              'var(--line)}\n'
                              '.wh-split small{font-size:9.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);font-weight:600}\n'
                              '.wh-split i{font-style:normal;font-size:13px}.wh-split b{font-weight:700;font-variant-numeric:tabular-nums}\n'
                              '.wh-split .g{color:var(--dim)}.wh-split .g2{color:var(--mut)}\n'
                              '.wh-ticks,.wh-ms{display:flex;flex-wrap:wrap;gap:6px;align-items:center}\n'
                              '.wh-t,.wh-m{display:inline-flex;gap:6px;align-items:center;border:1px solid var(--line2);border-radius:4px;padding:4px 7px;\n'
                              'background:var(--panel2);color:var(--fg);font-size:12.5px;white-space:nowrap}\n'
                              '.wh-t:hover,.wh-m:hover{text-decoration:none;border-color:var(--acc)}\n'
                              '.wh-t.on,.wh-m.on{background:var(--panel3);border-color:var(--mag);box-shadow:inset 0 -2px 0 var(--mag)}\n'
                              '.wh-m.off{opacity:.45;cursor:default}.wh-t b,.wh-m b{font-weight:650}.wh-t .n,.wh-m .n{font-variant-numeric:tabular-nums}\n'
                              '.wh-add{color:var(--dim);font-size:12px}\n'
                              '.wh-c{width:100%;height:auto;display:block;overflow:visible}.wh-c.nar{display:none}\n'
                              '.wh-empty{border:1px dashed var(--line);border-radius:10px;color:var(--dim);padding:44px 14px;text-align:center}\n'
                              '.wh-strip{overflow:hidden;border-top:1px solid var(--line);margin-top:2px}\n'
                              '.wh-strip>div{display:flex;flex-wrap:wrap;row-gap:8px;padding-top:8px;margin-left:-15px}\n'
                              '.ws{flex:1 1 170px;min-width:0;padding:0 14px;border-left:1px solid '
                              'var(--line);color:var(--fg);display:flex;flex-wrap:wrap;align-items:baseline;column-gap:8px}a.ws:hover{text-decoration:none}\n'
                              '.ws small{flex:1 0 100%;color:var(--cyan);font-size:10.5px;letter-spacing:.08em;text-transform:uppercase}\n'
                              '.ws .v{font-size:17px;font-weight:750;white-space:nowrap;font-variant-numeric:tabular-nums}.ws '
                              '.s{color:var(--dim);font-size:11.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}\n'
                              '@media '
                              '(max-width:700px){.wh{padding:12px}.wh-big{font-size:40px;letter-spacing:-1px}.wh-c.wide{display:none}.wh-c.nar{display:block}\n'
                              '.wh-row .wh-ticks{margin-left:0}.ws{flex:1 1 40%}}\n'
                              '@media (max-width:1100px){.side.fl{grid-template-columns:1fr}}\n'),
                             ('    """The Fleet page\'s top (see HERO_OPEN): left the figures and tickers, right the machine chips and the chart, the\n'
                              '    strip under both. `real` / `unreal` = the fleet\'s closed and open P&L, None when they do not add up to `mtm`."""\n',
                              '    """The Fleet page\'s top (see HERO_OPEN): the figures and tickers in one row, the machine chips, the chart across,\n'
                              '    the strip under it. `real` / `unreal` = the fleet\'s closed and open P&L, None when they do not add up to `mtm`."""\n'),
                             ('    wide = hero_chart(lines, ovs, now_min, 820, 230, False, "wide")   # drawn at about its own size on a laptop: words stay '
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
                              '            + f\'</div><div class="wh-r">{chips}{chart}{note}</div></div>\'\n',
                              '    # ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) one row (the number, Closed / Open / From high, the tickers), then the\n'
                              "    # chart across the section's whole width, low enough that the table under it is on the first screen; no note line\n"
                              '    wide = hero_chart(lines, ovs, now_min, 900, 170, False, "wide")   # drawn at about its own size on a laptop: words stay '
                              'readable\n'
                              '    chart = (wide + hero_chart(lines, ovs, now_min, 420, 150, True, "nar")) if wide else \\\n'
                              '        \'<div class="wh-empty">The day\\\'s line starts at the first order.</div>\'\n'
                              '    return (\'<section class="wh" data-testid="fleet-hero">\'\n'
                              '            f\'<div class="wh-lab"><span class="wh-live">LIVE</span>{label}</div>\'\n'
                              '            f\'<div class="wh-row"><div class="wh-big" data-testid="fleet-hero-figure">{money(mtm)}</div>{split}\'\n'
                              '            + (f\'<div class="wh-ticks">{"".join(ticks)}</div>\' if ticks else "")\n'
                              "            + f'</div>{chips}{chart}'\n"),
                             ('                   f\'<td class="tot">{money(mtm) if m["tot"] else "—"}<small>booked {inr(booked_net(tot)) if tot else '
                              '"—"}</small></td>\'\n',
                              '                   f\'<td class="tot">{money(mtm) if m["tot"] else "—"}</td>\'\n'
                              '                   f\'<td class="tot" data-col="booked">{money(booked_net(tot)) if tot else "—"}</td>\'   # ── '
                              'FLEET_DASH_LAYOUT_20261218 ── its own column\n'),
                             ('        trs.append(f\'<tr class="fleet"><td class="nm">Fleet</td>{fleet_tds}<td '
                              'class="tot">{money(total_mtm)}</td><td></td></tr>\')\n'
                              '        head = "".join(f"<th>{e(c)}</th>" for c in cols)\n'
                              '        grid = (f\'<div class="box"><h4>MACHINES × STRATEGIES · MTM TODAY <a href="/day">Day summary →</a></h4>\'\n'
                              '                f\'<div class="mx"><table><tr><th>Machine</th>{head}<th>MTM '
                              'today</th><th>Today</th></tr>{"".join(trs)}</table></div>\'\n',
                              '        trs.append(f\'<tr class="fleet"><td class="nm">Fleet</td>{fleet_tds}<td class="tot">{money(total_mtm)}</td>\'\n'
                              '                   f\'<td class="tot" data-col="booked">{money(total_booked)}</td><td></td></tr>\')\n'
                              '        head = "".join(f"<th>{e(c)}</th>" for c in cols)\n'
                              '        grid = (f\'<div class="box"><h4>MACHINES × STRATEGIES · MTM TODAY <a href="/day">Day summary →</a></h4>\'\n'
                              '                f\'<div class="mx"><table><tr><th>Machine</th>{head}<th>MTM today</th><th class="bk" title="Closed trades after '
                              'charges: the actual P&amp;L of the day so far">Booked after charges</th><th>Today</th></tr>{"".join(trs)}</table></div>\'\n'),
                             ('    body = hero + att + f\'<div class="side">{grid}{_feed(feed, labels)}</div>\'   # ── FLEET_ADMIN_IN_LICENSE_20261130 ── no '
                              'approval lists here\n',
                              '    # ── FLEET_DASH_LAYOUT_20261218 ── the top is as wide as the table; the live feed is back at the upper right\n'
                              '    body = f\'<div class="side fl"><div class="side-l">{hero}{att}{grid}</div>{_feed(feed, labels)}</div>\'   # ── '
                              'FLEET_ADMIN_IN_LICENSE_20261130 ── no approval lists here\n')],
 'monitor_server/test_monitor_server.py': [('      and \'data-chart="wide"\' in _t0 and \'data-chart="nar"\' in _t0\n'
                                            '      and "Dashed: NIFTY % from yesterday\'s close, on the right scale." in _t0\n'
                                            '      and _txt(_tk(_t0, "NIFTY")) == "NIFTY25,744.50+0.33%" and \'aria-pressed="true" href="/?ix=none"\' in '
                                            '_tk(_t0, "NIFTY")\n',
                                            '      and \'data-chart="wide"\' in _t0 and \'data-chart="nar"\' in _t0\n'
                                            '      and _txt(_tk(_t0, "NIFTY")) == "NIFTY25,744.50+0.33%" and \'aria-pressed="true" href="/?ix=none"\' in '
                                            '_tk(_t0, "NIFTY")\n'),
                                           ('      and h_pick.count("data-overlay=") == 4 and "Dashed: NIFTY and BANKNIFTY %" in h_pick\n',
                                            '      and h_pick.count("data-overlay=") == 4\n'),
                                           ('      ({k: v[v.find(\'data-index="NIFTY"\'):v.find(\'data-index="NIFTY"\') + 60] for k, v in r186.items()}, '
                                            'csp))\n'
                                            'uv.should_exit = True\n',
                                            '      ({k: v[v.find(\'data-index="NIFTY"\'):v.find(\'data-index="NIFTY"\') + 60] for k, v in r186.items()}, '
                                            'csp))\n'
                                            '# ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) the Fleet page on one screen: the top as wide as the table, the feed '
                                            'beside both\n'
                                            '_ix187 = lambda html, *marks: [html.index(m) for m in marks]   # noqa: E731\n'
                                            'h_att = hp(devs=[dict(h_devs[0], last_seen=_hnow - 4000)] + h_devs[1:])\n'
                                            '_o0 = _ix187(h0, \'<div class="side fl"><div class="side-l"><section class="wh"\', \'<div class="wh-row"><div '
                                            'class="wh-big"\',\n'
                                            '             \'<div class="wh-split">\', \'<div class="wh-ticks">\', \'data-testid="fleet-hero-machines"\', '
                                            '\'data-chart="wide"\',\n'
                                            '             \'data-testid="fleet-hero-strip"\', "MACHINES × STRATEGIES", "LIVE FEED")\n'
                                            '_mx = h0[h0.index(\'<div class="mx">\'):h0.index(\'<div class="legend">\')]\n'
                                            '_bk = [re.sub(r"<[^>]+>", "", c) for c in re.findall(r\'data-col="booked">(.*?)</td>\', _mx)]\n'
                                            'check("TC-MONSRV-0187 the Fleet page\'s layout: the top, Needs attention and the machines table share the left '
                                            'column and "\n'
                                            '      "the live feed sits beside all of it; in the top the big number, Closed / Open / From high and the tickers '
                                            'are "\n'
                                            '      "one row, then the machine chips, the chart across the section (drawn low, 900 × 170) and the strip; no "\n'
                                            '      "\'Dashed:\' note; the table has a \'Booked after charges\' column (closed trades minus charges, \'—\' for '
                                            'a machine "\n'
                                            '      "with no report) with the fleet\'s sum in the last row, and the MTM cell no longer carries it",\n'
                                            '      _o0 == sorted(_o0) and "wh-note" not in h0 and "Dashed:" not in h0 and \'viewBox="0 0 900 194"\' in h0\n'
                                            '      and h_att.index(\'<section class="wh"\') < h_att.index("NEEDS ATTENTION") < h_att.index("MACHINES × '
                                            'STRATEGIES") < h_att.index("LIVE FEED")\n'
                                            '      and re.search(r\'<th>MTM today</th><th class="bk" title="[^"]+">Booked after charges</th><th>Today</th>\', '
                                            '_mx) is not None\n'
                                            '      and _bk == ["—", "+₹3,090", "+₹3,000", "+₹6,090"] and "<small>booked" not in _mx\n'
                                            '      and "@media (max-width:1100px){.side.fl{grid-template-columns:1fr}}" in pages.CSS,\n'
                                            '      (_o0, _bk, "NEEDS ATTENTION" in h_att))\n'
                                            'uv.should_exit = True\n')]}
NEW = {}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_fleet_dash_layout.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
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
    home = tempfile.mkdtemp(prefix="fleet_dash_layout_")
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
