#!/usr/bin/env python3
# apply_pf_dte_periods.py — fence PF_DTE_PERIODS_20261219 (TD-305)
# 19 Dec 2026, asked by Anbu on v12.0.103's Backtest → Portfolio → Day · Week · Month tab: "Instead of weekday i want
# DTE based categorisation - that will be helpful."
#
# App (frontend only; ships with the next app release):
#   edit  frontend/src/pages/backtest/portfolioStats.js     the "DTE" grouping in place of "Weekday": one row a DTE
#                                                           (0 DTE · expiry day first, Unknown last); a trade goes to
#                                                           the DTE it was ENTERED at and carries what it booked at
#                                                           its close; Trades, Green trades, Days (entry days at that
#                                                           DTE), Green days and Average a day on the combined net
#   edit  frontend/src/pages/backtest/PortfolioInsights.jsx the DTE pill, its columns and its note; a page last left
#                                                           on Weekday opens on DTE
#   edit  frontend/src/pages/backtest/Portfolio.jsx         each trade's DTE and entry time travel with its P&L
# DTE = trading sessions from entry day to the contract's own expiry, the figure the backend already attaches to every
# trade of a run (GET /api/backtest/runs/{id}, trading_calendar.attach_dte), the same as a run's own DTE breakdown.
# Nothing in the backend changes.
# Tests: frontend/scripts/test_portfolio_lots.mjs TC-PFLOTS-0015, 0016 new; 0007 and 0014 read DTE in place of Weekday.
# Run: python3 apply_pf_dte_periods.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "PF_DTE_PERIODS_20261219"
PARENTS = {'frontend/scripts/test_portfolio_lots.mjs': 'PF_LOTS_DIAL_20261219',
 'frontend/src/pages/backtest/Portfolio.jsx': 'PF_LOTS_DIAL_20261219',
 'frontend/src/pages/backtest/PortfolioInsights.jsx': 'PF_LOTS_DIAL_20261219',
 'frontend/src/pages/backtest/portfolioStats.js': 'PF_LOTS_DIAL_20261219'}
EDITS = {'frontend/scripts/test_portfolio_lots.mjs': [('  entry_price: s[4], exit_price: s[5], ...PRICED[lots][i],\n}));\n',
                                               '  entry_price: s[4], exit_price: s[5], ...PRICED[lots][i],\n'
                                               '  ...(tag === "V" && j === 3 ? {} : { dte: j % 5 }),   // ── PF_DTE_PERIODS_20261219 ── sessions to expiry (one Velvet '
                                               'row has none)\n'
                                               '}));\n'),
                                              ('\n'
                                               'await tc("TC-PFLOTS-0007", "Net by day, week, month, quarter, year, financial year and weekday: every table adds up to '
                                               'the portfolio\'s net; the month "\n'
                                               '  + "table is the page\'s own monthly table; weeks start on Monday and an idle week is listed; 31 Mar and 1 Apr (IST) '
                                               'fall in different "\n'
                                               '  + "financial years; weekdays run Monday first with their day counts", async () => {\n'
                                               '  const { pf } = three();\n',
                                               '\n'
                                               'await tc("TC-PFLOTS-0007", "Net by day, week, month, quarter, year, financial year and DTE: every table adds up to the '
                                               'portfolio\'s net; the month "\n'
                                               '  + "table is the page\'s own monthly table; weeks start on Monday and an idle week is listed; 31 Mar and 1 Apr (IST) '
                                               'fall in different "\n'
                                               '  + "financial years; DTE runs 0 first, Unknown last, with its day counts", async () => {\n'
                                               '  const { pf } = three();\n'),
                                              ('  ok(d.rows.length === pf.days.length && d.rows.every((r, i) => r.key === pf.days[i].day && near(r.total, '
                                               'pf.days[i].total, 1e-9)), "day rows differ from the page\'s days");\n'
                                               '  const wd = L.periodTable(pf, "weekday");\n'
                                               '  ok(wd.rows[0].label === "Monday" && wd.rows.map((r) => r.key).join("") === "12345" + (wd.rows.length > 5 ? "0" : ""), '
                                               'wd.rows.map((r) => r.label).join("|"));\n'
                                               '  ok(wd.rows.reduce((a, r) => a + r.days, 0) === pf.days.length && wd.rows.every((r) => r.greenDays + r.redDays <= '
                                               'r.days), "weekday day counts");\n'
                                               '  const cs = L.columnStats(["a", "b", "c", "d", "e", "f"], [5, -1, -2, 0, -3, 9], [true, true, true, false, true, '
                                               'true]);\n',
                                               '  ok(d.rows.length === pf.days.length && d.rows.every((r, i) => r.key === pf.days[i].day && near(r.total, '
                                               'pf.days[i].total, 1e-9)), "day rows differ from the page\'s days");\n'
                                               '  const dt = L.periodTable(pf, "dte");   // ── PF_DTE_PERIODS_20261219 ── (was weekday)\n'
                                               '  ok(dt.rows.map((r) => r.key).join(",") === "0,1,2,3,4,?" && dt.rows[0].label === "0 DTE · expiry day" && '
                                               'dt.rows[5].label === "Unknown",\n'
                                               '    dt.rows.map((r) => r.label).join("|"));\n'
                                               '  ok(dt.rows.every((r) => r.greenDays + r.redDays <= r.days && r.days >= 1 && r.greenTrades <= r.n.reduce((a, b) => a + '
                                               'b, 0)), "dte day counts");\n'
                                               '  ok(!L.PERIOD_UNITS.some(([k]) => k === "weekday"), "Weekday is gone from the choices");\n'
                                               '  const cs = L.columnStats(["a", "b", "c", "d", "e", "f"], [5, -1, -2, 0, -3, 9], [true, true, true, false, true, '
                                               'true]);\n'),
                                              ('  ok(near(body.kpis.combined_net, pf.combinedNet, 1e-9) && body.portfolio_sizing === null, "kpis");\n'
                                               '  const asRun = L.buildPortfolioReportPayload({ ...L.composePortfolio([entryOf("A", 2), entryOf("B", 3)], {}), shared: '
                                               'null, lotsDial: null }, {});\n'
                                               '  ok(asRun.strategies[0].sizing.base_lots === 2 && asRun.strategies[0].sizing.mode === "fixed", "as run is unchanged");\n'
                                               '});\n'
                                               '\n'
                                               '// ── the page ──\n',
                                               '  ok(near(body.kpis.combined_net, pf.combinedNet, 1e-9) && body.portfolio_sizing === null, "kpis");\n'
                                               '  const asRun = L.buildPortfolioReportPayload({ ...L.composePortfolio([entryOf("A", 2), entryOf("B", 3)], {}), shared: '
                                               'null, lotsDial: null }, {});\n'
                                               '  ok(asRun.strategies[0].sizing.base_lots === 2 && asRun.strategies[0].sizing.mode === "fixed", "as run is unchanged");\n'
                                               '});\n'
                                               '\n'
                                               'await tc("TC-PFLOTS-0015", "DTE table: each trade goes to the DTE it was entered at (an overnight trade stays at its '
                                               'entry DTE), every "\n'
                                               '  + "strategy\'s column adds up to its net; Trades, Green trades, Days (entry days at that DTE) and Green days are '
                                               'counted on the combined net "\n'
                                               '  + "of those trades; a trade with no DTE is Unknown, listed last", async () => {   // ── PF_DTE_PERIODS_20261219 ──\n'
                                               '  const ev = (entry, exit, dte, net) => ({ ts: ts(exit[0], exit[1]), ets: ts(entry[0], entry[1]), dte, net });\n'
                                               '  const pf = { perStrat: [\n'
                                               '    { events: [ev(["2024-01-02", 10], ["2024-01-02", 14], 0, 500), ev(["2024-01-03", 10], ["2024-01-04", 11], 2, -300),\n'
                                               '               ev(["2024-01-09", 10], ["2024-01-09", 12], 0, -200), ev(["2024-01-10", 10], ["2024-01-10", 12], '
                                               'undefined, 50)] },\n'
                                               '    { events: [ev(["2024-01-02", 9], ["2024-01-02", 15], 0, -100), ev(["2024-01-03", 9], ["2024-01-03", 15], 2, 700),\n'
                                               '               ev(["2024-01-05", 9], ["2024-01-05", 15], "4", 40)] } ] };\n'
                                               '  const t = L.periodTable(pf, "dte");\n'
                                               '  ok(t.rows.map((r) => r.key).join(",") === "0,2,4,?", t.rows.map((r) => r.key).join(","));\n'
                                               '  const [z, two, four, unk] = t.rows;\n'
                                               '  ok(z.per[0] === 300 && z.per[1] === -100 && z.total === 200 && z.n.join() === "2,1" && z.greenTrades === 1, '
                                               'JSON.stringify(z));\n'
                                               '  ok(z.days === 2 && z.greenDays === 1 && z.redDays === 1, `0 DTE days ${z.days}/${z.greenDays}/${z.redDays}`);   // 2 '
                                               'Jan +400, 9 Jan −200\n'
                                               '  ok(two.total === 400 && two.days === 1 && two.greenDays === 1 && two.greenTrades === 1, JSON.stringify(two));      // '
                                               '3 Jan: −300 (closed 4 Jan) + 700\n'
                                               '  ok(four.per[1] === 40 && four.label === "4 DTE" && unk.label === "Unknown" && unk.per[0] === 50 && unk.days === 1, '
                                               'JSON.stringify([four, unk]));\n'
                                               '  ok(t.rows.reduce((a, r) => a + r.per[0], 0) === 50 && t.rows.reduce((a, r) => a + r.per[1], 0) === 640, "columns add '
                                               'up");\n'
                                               '  ok(L.dteKeyOf(null) === "?" && L.dteKeyOf("") === "?" && L.dteKeyOf(-1) === "?" && L.dteKeyOf("x") === "?" && '
                                               'L.dteKeyOf(0) === "0" && L.dteKeyOf("3") === "3", "keys");\n'
                                               '});\n'
                                               '\n'
                                               '// ── the page ──\n'),
                                              ('await tc("TC-PFLOTS-0014", "The Day · Week · Month tab (Monthly before): Month by default with the scoreboard; Week, '
                                               'Day, Quarter, Year, Financial year and "\n'
                                               '  + "Weekday redraw the table; Red only and Worst first work; the tab follows the lots on the dial. The Drawdowns tab '
                                               'lists the falls and the "\n'
                                               '  + "stretches. The launcher offers Velvet, Ionic and Ember, and stages a run for each strategy picked", async () => {\n',
                                               'await tc("TC-PFLOTS-0014", "The Day · Week · Month tab (Monthly before): Month by default with the scoreboard; Week, '
                                               'Day, Quarter, Year, Financial year and "\n'
                                               '  + "DTE redraw the table; Red only and Worst first work; the tab follows the lots on the dial. The Drawdowns tab lists '
                                               'the falls and the "\n'
                                               '  + "stretches. The launcher offers Velvet, Ionic and Ember, and stages a run for each strategy picked", async () => '
                                               '{\n'),
                                              ('  await until(() => rowsOf()[0].children[4].textContent === money(worst.total), "worst first");\n'
                                               '  click(q(p, \'[data-testid="pf-period-unit-weekday"]\'));\n'
                                               '  await until(() => rowsOf()[0].children[0].textContent === "Monday" && !q(p, \'[data-testid="pf-period-stats"]\'), '
                                               '"weekdays");\n'
                                               '  ok(localStorage.getItem("scalp.portfolio.periodUnit") === "weekday", "the unit is remembered");\n'
                                               '  click(q(p, \'[data-testid="pf-tab-drawdowns"]\'));\n',
                                               '  await until(() => rowsOf()[0].children[4].textContent === money(worst.total), "worst first");\n'
                                               '  click(q(p, \'[data-testid="pf-period-unit-dte"]\'));   // ── PF_DTE_PERIODS_20261219 ── (was Weekday)\n'
                                               '  const dt = L.periodTable(pf, "dte");\n'
                                               '  await until(() => rowsOf()[0].children[0].textContent === "0 DTE · expiry day" && !q(p, '
                                               '\'[data-testid="pf-period-stats"]\'), "DTE rows");\n'
                                               '  const heads = qa(p, \'[data-testid="pf-period-table"] th\').map((h) => h.textContent);\n'
                                               '  ok(rowsOf().length === dt.rows.length && rowsOf()[rowsOf().length - 1].children[0].textContent === "Unknown"\n'
                                               '    && heads.slice(-5).join("|") === "Trades|Green trades|Days|Green days|Average a day"\n'
                                               '    && rowsOf()[0].children[4].textContent === money(dt.rows[0].total)\n'
                                               '    && rowsOf()[0].children[5].textContent === String(dt.rows[0].n.reduce((a, b) => a + b, 0)), `DTE table '
                                               '${heads.join("|")}`);\n'
                                               '  ok(localStorage.getItem("scalp.portfolio.periodUnit") === "dte" && !q(p, \'[data-testid="pf-period-unit-weekday"]\'), '
                                               '"the unit is remembered; no Weekday");\n'
                                               '  click(q(p, \'[data-testid="pf-tab-drawdowns"]\'));\n'),
                                              ('  p.unmount();\n});\n\nconsole.log(`\\n${pass} passed, ${fail} failed`);\nprocess.exit(fail ? 1 : 0);\n',
                                               '  p.unmount();\n'
                                               '});\n'
                                               '\n'
                                               'await tc("TC-PFLOTS-0016", "A Portfolio page last left on Weekday opens the Day · Week · Month tab on DTE (Weekday is no '
                                               'longer offered); a page "\n'
                                               '  + "with no remembered choice opens on Month", async () => {   // ── PF_DTE_PERIODS_20261219 ──\n'
                                               '  for (const [saved, want] of [["weekday", "0 DTE · expiry day"], [null, "Jan 2024"]]) {\n'
                                               '    localStorage.clear();\n'
                                               '    if (saved) localStorage.setItem("scalp.portfolio.periodUnit", saved);\n'
                                               '    const p = fresh();\n'
                                               '    await composed(p);\n'
                                               '    click(q(p, \'[data-testid="pf-tab-periods"]\'));\n'
                                               '    await until(() => q(p, \'[data-testid="pf-period-row"]\') && q(p, '
                                               '\'[data-testid="pf-period-row"]\').children[0].textContent === want, `opens on ${want}`);\n'
                                               '    ok(!q(p, \'[data-testid="pf-period-unit-weekday"]\') && q(p, \'[data-testid="pf-period-unit-dte"]\').textContent === '
                                               '"DTE", "the choices");\n'
                                               '    p.unmount();\n'
                                               '  }\n'
                                               '});\n'
                                               '\n'
                                               'console.log(`\\n${pass} passed, ${fail} failed`);\n'
                                               'process.exit(fail ? 1 : 0);\n')],
 'frontend/src/pages/backtest/Portfolio.jsx': [('    const events = closed\n'
                                                '      .map((t) => ({ ts: t.exit_ts, net: useTax ? netOf(t) * plan.factorOf(t) : netOf(t) }))\n'
                                                '      .sort((a, b) => a.ts - b.ts);\n',
                                                '    const events = closed\n'
                                                '      .map((t) => ({ ts: t.exit_ts, net: useTax ? netOf(t) * plan.factorOf(t) : netOf(t),\n'
                                                '                     dte: t.dte, ets: t.entry_ts }))   // ── PF_DTE_PERIODS_20261219 ── the DTE table groups by these\n'
                                                '      .sort((a, b) => a.ts - b.ts);\n')],
 'frontend/src/pages/backtest/PortfolioInsights.jsx': [('//   PeriodsTab    the old Monthly tab, now by day / week / month / quarter / year /\n'
                                                        '//                 financial year / weekday: the scoreboard, then one row a period.\n'
                                                        '//   DrawdownsTab  every fall of the combined curve from a high, the worst\n'
                                                        '//                 stretches of 1 week … 1 year, and the red-day runs.\n'
                                                        '// All figures come from the composed `pf` through portfolioStats.js, so they\n'
                                                        '// follow the basis (tax) and the sizing (as run / set lots / shared equity) shown.\n'
                                                        'import React, { useMemo, useState } from "react";\n'
                                                        'import { PERIOD_UNITS, unitNoun, periodTable, periodLabel, drawdownEpisodes, rollingWindows, dayStreaks,\n'
                                                        '         dayLabel, istDayOf } from "./portfolioStats";\n'
                                                        '\n'
                                                        '// A share that is not quite all (or not quite none) never prints as 100% (or 0%).\n'
                                                        'const pct0 = (v) => { const r = Math.round(v); return `${v < 100 && r >= 100 ? 99 : v > 0 && r <= 0 ? 1 : r}%`; '
                                                        '};\n'
                                                        'const UNIT_KEY = "scalp.portfolio.periodUnit";\n'
                                                        'const readUnit = () => {\n'
                                                        '  try { const u = localStorage.getItem(UNIT_KEY); return PERIOD_UNITS.some(([k]) => k === u) ? u : "month"; } '
                                                        'catch { return "month"; }\n'
                                                        '};\n',
                                                        '//   PeriodsTab    the old Monthly tab, now by day / week / month / quarter / year /\n'
                                                        '//                 financial year / DTE (PF_DTE_PERIODS_20261219, in place of weekday):\n'
                                                        '//                 the scoreboard, then one row a period.\n'
                                                        '//   DrawdownsTab  every fall of the combined curve from a high, the worst\n'
                                                        '//                 stretches of 1 week … 1 year, and the red-day runs.\n'
                                                        '// All figures come from the composed `pf` through portfolioStats.js, so they\n'
                                                        '// follow the basis (tax) and the sizing (as run / set lots / shared equity) shown.\n'
                                                        'import React, { useMemo, useState } from "react";\n'
                                                        'import { PERIOD_UNITS, unitNoun, periodTable, periodLabel, drawdownEpisodes, rollingWindows, dayStreaks, '
                                                        'DTE_UNKNOWN,\n'
                                                        '         dayLabel, istDayOf } from "./portfolioStats";\n'
                                                        '\n'
                                                        '// A share that is not quite all (or not quite none) never prints as 100% (or 0%).\n'
                                                        'const pct0 = (v) => { const r = Math.round(v); return `${v < 100 && r >= 100 ? 99 : v > 0 && r <= 0 ? 1 : r}%`; '
                                                        '};\n'
                                                        'const UNIT_KEY = "scalp.portfolio.periodUnit";\n'
                                                        'const readUnit = () => {\n'
                                                        '  try {\n'
                                                        '    const u0 = localStorage.getItem(UNIT_KEY);\n'
                                                        '    const u = u0 === "weekday" ? "dte" : u0;             // ── PF_DTE_PERIODS_20261219 ── DTE took Weekday\'s '
                                                        'place\n'
                                                        '    return PERIOD_UNITS.some(([k]) => k === u) ? u : "month";\n'
                                                        '  } catch { return "month"; }\n'
                                                        '};\n'),
                                                       ('  const table = useMemo(() => periodTable(pf, unit), [pf, unit]);\n'
                                                        '  const isWd = unit === "weekday";\n'
                                                        '  const rows = useMemo(() => {\n'
                                                        '    let r = table.rows;\n'
                                                        '    if (isWd) return r;                                    // five rows, always Monday first\n'
                                                        '    if (show === "red") r = r.filter((x) => x.traded && x.total < 0);\n'
                                                        '    if (order === "new") r = [...r].reverse();\n'
                                                        '    else if (order === "worst") r = [...r].sort((a, b) => a.total - b.total);\n'
                                                        '    return r;\n'
                                                        '  }, [table, show, order, isWd]);\n'
                                                        '  const noun = unitNoun(unit);\n',
                                                        '  const table = useMemo(() => periodTable(pf, unit), [pf, unit]);\n'
                                                        '  const isDte = unit === "dte";   // ── PF_DTE_PERIODS_20261219 ── no scoreboard, no filters: one row a DTE\n'
                                                        '  const rows = useMemo(() => {\n'
                                                        '    let r = table.rows;\n'
                                                        '    if (isDte) return r;                                    // 0 DTE first, Unknown last\n'
                                                        '    if (show === "red") r = r.filter((x) => x.traded && x.total < 0);\n'
                                                        '    if (order === "new") r = [...r].reverse();\n'
                                                        '    else if (order === "worst") r = [...r].sort((a, b) => a.total - b.total);\n'
                                                        '    return r;\n'
                                                        '  }, [table, show, order, isDte]);\n'
                                                        '  const noun = unitNoun(unit);\n'),
                                                       ('      </div>\n      {!isWd && (\n        <div style={{ overflowX: "auto" }}>\n',
                                                        '      </div>\n      {!isDte && (\n        <div style={{ overflowX: "auto" }}>\n'),
                                                       ('      )}\n'
                                                        '      {!isWd && (\n'
                                                        '        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 8, '
                                                        'fontSize: 11.5, color: c.text.muted }}>\n',
                                                        '      )}\n'
                                                        '      {!isDte && (\n'
                                                        '        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 8, '
                                                        'fontSize: 11.5, color: c.text.muted }}>\n'),
                                                       ('              <th style={{ ...head, ...typography.label, color: c.text.primary }}>Combined</th>\n'
                                                        '              {isWd && <><th style={{ ...head, ...typography.label, color: c.text.muted }}>Days</th>\n'
                                                        '                <th style={{ ...head, ...typography.label, color: c.text.muted }}>Green days</th>\n',
                                                        '              <th style={{ ...head, ...typography.label, color: c.text.primary }}>Combined</th>\n'
                                                        '              {isDte && <><th style={{ ...head, ...typography.label, color: c.text.muted }}>Trades</th>\n'
                                                        '                <th style={{ ...head, ...typography.label, color: c.text.muted }}>Green trades</th>\n'
                                                        '                <th style={{ ...head, ...typography.label, color: c.text.muted }}>Days</th>\n'
                                                        '                <th style={{ ...head, ...typography.label, color: c.text.muted }}>Green days</th>\n'),
                                                       ('                <td style={{ ...cell, fontWeight: 800, ...pnlStyle(m.total) }}>{m.traded ? money(m.total) : '
                                                        '<span style={{ color: c.text.muted }}>—</span>}</td>\n'
                                                        '                {isWd && <>\n'
                                                        '                  <td style={cell}>{m.days}</td>\n',
                                                        '                <td style={{ ...cell, fontWeight: 800, ...pnlStyle(m.total) }}>{m.traded ? money(m.total) : '
                                                        '<span style={{ color: c.text.muted }}>—</span>}</td>\n'
                                                        '                {isDte && <>\n'
                                                        '                  <td style={cell}>{m.n.reduce((a, b) => a + b, 0)}</td>\n'
                                                        '                  <td style={cell}>{m.n.some((x) => x > 0) ? `${((m.greenTrades / m.n.reduce((a, b) => a + b, '
                                                        '0)) * 100).toFixed(0)}%` : "—"}</td>\n'
                                                        '                  <td style={cell}>{m.days}</td>\n'),
                                                       ('      <div style={{ marginTop: spacing.md, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>\n'
                                                        '        {isWd\n'
                                                        '          ? "Each trade is counted on the weekday it closed. A weekday that carries most of the profit, or most '
                                                        'of the losses, is worth knowing before you size up."\n'
                                                        '          : unit === "day"\n',
                                                        '      <div style={{ marginTop: spacing.md, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>\n'
                                                        '        {isDte\n'
                                                        '          ? <>DTE is the number of trading sessions from the day a trade was entered to its contract&apos;s '
                                                        'expiry (0 = expiry day), the same figure as each\n'
                                                        '            run&apos;s own DTE breakdown, so it reads the same before and after expiry moved from Thursday to '
                                                        'Tuesday. A trade is counted at the DTE it was\n'
                                                        '            entered and with what it booked when it closed. A day is a day on which a trade was entered at that '
                                                        'DTE; its figure is the combined net of\n'
                                                        '            those trades.{rows.some((r) => r.key === DTE_UNKNOWN) ? " Unknown: trades whose contract expiry '
                                                        'could not be placed on the trading calendar." : ""}</>\n'
                                                        '          : unit === "day"\n')],
 'frontend/src/pages/backtest/portfolioStats.js': [('//   periodTable      net per strategy and combined by day, week, month, quarter,\n'
                                                    '//                    calendar year, financial year or weekday, with a scoreboard\n'
                                                    '//   drawdownEpisodes every fall of the combined curve from a high: how deep, how\n',
                                                    '//   periodTable      net per strategy and combined by day, week, month, quarter,\n'
                                                    '//                    calendar year, financial year or DTE (PF_DTE_PERIODS_20261219), with a scoreboard\n'
                                                    '//   drawdownEpisodes every fall of the combined curve from a high: how deep, how\n'),
                                                   ('  ["day", "Day"], ["week", "Week"], ["month", "Month"], ["quarter", "Quarter"],\n'
                                                    '  ["year", "Year"], ["fy", "Financial year"], ["weekday", "Weekday"],\n'
                                                    '];\n'
                                                    'const UNIT_NOUN = { day: "days", week: "weeks", month: "months", quarter: "quarters", year: "years", fy: "financial '
                                                    'years", weekday: "weekdays" };\n'
                                                    'export const unitNoun = (u) => UNIT_NOUN[u] || "periods";\n',
                                                    '  ["day", "Day"], ["week", "Week"], ["month", "Month"], ["quarter", "Quarter"],\n'
                                                    '  ["year", "Year"], ["fy", "Financial year"], ["dte", "DTE"],   // ── PF_DTE_PERIODS_20261219 ── DTE in place of '
                                                    'Weekday\n'
                                                    '];\n'
                                                    'const UNIT_NOUN = { day: "days", week: "weeks", month: "months", quarter: "quarters", year: "years", fy: "financial '
                                                    'years", dte: "days to expiry" };\n'
                                                    'export const unitNoun = (u) => UNIT_NOUN[u] || "periods";\n'),
                                                   ('    case "fy": return String(m >= fyMonth ? y : y - 1);  // the year the FY starts in\n'
                                                    '    case "weekday": return String(new Date(utc(iso)).getUTCDay());\n'
                                                    '    default: return iso.slice(0, 7);\n',
                                                    '    case "fy": return String(m >= fyMonth ? y : y - 1);  // the year the FY starts in\n'
                                                    '    default: return iso.slice(0, 7);\n'),
                                                   ('    case "fy": return `FY ${key}-${pad((Number(key) + 1) % 100)}`;\n'
                                                    '    case "weekday": return WD[Number(key)] || key;\n'
                                                    '    default: return `${MON[Number(key.slice(5, 7)) - 1]} ${key.slice(0, 4)}`;\n'
                                                    '  }\n'
                                                    '}\n',
                                                    '    case "fy": return `FY ${key}-${pad((Number(key) + 1) % 100)}`;\n'
                                                    '    case "dte": return key === DTE_UNKNOWN ? "Unknown" : key === "0" ? "0 DTE · expiry day" : `${key} DTE`;   // ── '
                                                    'PF_DTE_PERIODS_20261219 ──\n'
                                                    '    default: return `${MON[Number(key.slice(5, 7)) - 1]} ${key.slice(0, 4)}`;\n'
                                                    '  }\n'
                                                    '}\n'
                                                    "// ── PF_DTE_PERIODS_20261219 ── a trade's DTE: trading sessions from the day it was ENTERED to its contract's\n"
                                                    '// expiry, 0 = expiry day. The backend attaches it to every trade of a run (GET /runs/{id}, trading_calendar\n'
                                                    "// attach_dte), the same figure as a run's own DTE breakdown. No figure (no expiry, no calendar) = Unknown.\n"
                                                    'export const DTE_UNKNOWN = "?";\n'
                                                    'export function dteKeyOf(dte) {\n'
                                                    '  const d = Number(dte);\n'
                                                    '  return dte != null && dte !== "" && Number.isFinite(d) && d >= 0 ? String(Math.floor(d)) : DTE_UNKNOWN;\n'
                                                    '}\n'),
                                                   ('// are calendar-continuous (a period nobody traded is shown, so red runs are real\n'
                                                    '// consecutive periods); day lists the days somebody realised a trade; weekday\n'
                                                    '// is Monday…Friday (plus a weekend day if a special session traded).\n',
                                                    '// are calendar-continuous (a period nobody traded is shown, so red runs are real\n'
                                                    '// consecutive periods); day lists the days somebody realised a trade; dte\n'
                                                    '// is Monday…Friday (plus a weekend day if a special session traded).\n'),
                                                   ('  };\n'
                                                    '  const dayTot = new Map();                              // weekday unit: the combined day totals behind each '
                                                    'weekday\n'
                                                    '  pf.perStrat.forEach((s, i) => {\n'
                                                    '    for (const e of s.events) {\n'
                                                    '      const d = istDayOf(e.ts);\n'
                                                    '      const r = rowOf(periodKeyOf(d, unit, fyMonth));\n'
                                                    '      r.per[i] += e.net; r.n[i] += 1; r.total += e.net;\n'
                                                    '      if (unit === "weekday") dayTot.set(d, (dayTot.get(d) || 0) + e.net);\n'
                                                    '    }\n'
                                                    '  });\n'
                                                    '  let keys = [...map.keys()].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));\n'
                                                    '  if (keys.length && unit !== "day" && unit !== "weekday") {\n'
                                                    '    const last = keys[keys.length - 1];\n'
                                                    '    for (let key = keys[0], guard = 0; key < last && guard < 5000; key = nextKey(key, unit), guard++) rowOf(key);\n'
                                                    '    keys = [...map.keys()].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));\n'
                                                    '  }\n'
                                                    '  if (unit === "weekday") {\n'
                                                    '    keys = keys.sort((a, b) => ((Number(a) + 6) % 7) - ((Number(b) + 6) % 7));   // Monday first\n'
                                                    '    for (const key of keys) { const r = map.get(key); r.days = 0; r.greenDays = 0; r.redDays = 0; }\n'
                                                    '    for (const [d, v] of dayTot) {\n'
                                                    '      const r = map.get(periodKeyOf(d, "weekday"));\n'
                                                    '      r.days += 1; if (v > 0) r.greenDays += 1; else if (v < 0) r.redDays += 1;\n',
                                                    '  };\n'
                                                    '  // ── PF_DTE_PERIODS_20261219 ── dte unit: a trade goes to the DTE it was entered at; the combined net of the\n'
                                                    "  // trades entered on one day at one DTE makes that day's figure (Days, Green days, Average a day).\n"
                                                    '  const isDte = unit === "dte";\n'
                                                    '  const dayTot = new Map();                              // dte unit: "<key>|<entry day>" -> combined net\n'
                                                    '  pf.perStrat.forEach((s, i) => {\n'
                                                    '    for (const e of s.events) {\n'
                                                    '      const d = istDayOf(e.ts);\n'
                                                    '      const key = isDte ? dteKeyOf(e.dte) : periodKeyOf(d, unit, fyMonth);\n'
                                                    '      const r = rowOf(key);\n'
                                                    '      r.per[i] += e.net; r.n[i] += 1; r.total += e.net;\n'
                                                    '      if (isDte) {\n'
                                                    '        const dk = `${key}|${istDayOf(e.ets || e.ts)}`;\n'
                                                    '        dayTot.set(dk, (dayTot.get(dk) || 0) + e.net);\n'
                                                    '        r.greenTrades = (r.greenTrades || 0) + (e.net > 0 ? 1 : 0);\n'
                                                    '      }\n'
                                                    '    }\n'
                                                    '  });\n'
                                                    '  let keys = [...map.keys()].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));\n'
                                                    '  if (keys.length && unit !== "day" && !isDte) {\n'
                                                    '    const last = keys[keys.length - 1];\n'
                                                    '    for (let key = keys[0], guard = 0; key < last && guard < 5000; key = nextKey(key, unit), guard++) rowOf(key);\n'
                                                    '    keys = [...map.keys()].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));\n'
                                                    '  }\n'
                                                    '  if (isDte) {                                           // 0 DTE first, Unknown last\n'
                                                    '    const ord = (k) => (k === DTE_UNKNOWN ? Infinity : Number(k));\n'
                                                    '    keys = keys.sort((a, b) => ord(a) - ord(b));\n'
                                                    '    for (const key of keys) { const r = map.get(key); r.days = 0; r.greenDays = 0; r.redDays = 0; r.greenTrades = '
                                                    'r.greenTrades || 0; }\n'
                                                    '    for (const [dk, v] of dayTot) {\n'
                                                    '      const r = map.get(dk.slice(0, dk.indexOf("|")));\n'
                                                    '      r.days += 1; if (v > 0) r.greenDays += 1; else if (v < 0) r.redDays += 1;\n')]}
NEW = {}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_pf_dte_periods.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["frontend/scripts/test_portfolio_lots.mjs"]
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(s)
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
    home = tempfile.mkdtemp(prefix="pf_dte_periods_")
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
print(f"ok {FENCE} applied. Commit the files listed above and this script. It ships with the next app release.")
