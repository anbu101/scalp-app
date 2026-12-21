#!/usr/bin/env python3
# apply_fleet_strat_one.py — fence FLEET_STRAT_ONE_20261221 (TD-312; DEF-230, DEF-231, DEF-232)
# 21 Dec 2026, after Anbu tried the strategy detail of TD-311 (v12.0.107) on the real fleet. He said: "LTP not getting
# updated so does the P&L on legs", "Trades entered on previous days should have date pre-fixed to them", and "We shall
# restrict to have the details open only for one startegy at a time. When you click the next strategy, the old one
# should close its view." He also asked for a test of the app and the website for more defects; that found DEF-232.
#
# What it does, website and app:
#   TD-312   one strategy open at a time: opening a box closes the one that was open (any machine). On the website an
#            address with several x opens the last one alone.
#   DEF-230  the fleet's machine ran v12.0.106, which sends no live prices, so LTP and P&L read "—" and the reason was
#            one faint line under the legs. Now the panel says it at the top, in amber: the version that machine runs
#            and the version to update to (v12.0.107). No "Prices as ..." line when there are no prices.
#   DEF-231  a leg entered on an earlier day (carried overnight) shows that date before its time, open or closed:
#            "18 Dec 09:18 -> 09:16".
#   DEF-232  app only: Trades -> and Back closed the open box. The open box is now kept in memory while the app is
#            open (the page stores nothing in the browser).
#
# Website (goes live with ./monitor_server/deploy-monitor.command):
#   edit  monitor_server/pages.py            X_MAX 1, x_picks keeps the last, _x_toggled replaces; strategy_detail()
#                                             gives each leg `entry_day` and the panel its `note`; the note's style
#   edit  monitor_server/app_fleet.py        passes the machine's app version for the note
# App, the Fleet page (ships with the next app release):
#   edit  frontend/src/pages/Fleet.jsx                 one open box, remembered in memory
#   edit  frontend/src/pages/FleetStrategyDetail.jsx   the date, the note at the top
# Tests: monitor_server/test_monitor_server.py TC-MONSRV-0196..0198 (0191 and 0192 follow one-at-a-time);
#        monitor_server/test_app_fleet.py TC-MONSRV-0199; frontend/scripts/test_fleet_views.mjs TC-FLEETAPP-0052
#        (0051 follows one-at-a-time).
# Run: python3 apply_fleet_strat_one.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "FLEET_STRAT_ONE_20261221"
PARENTS = {'frontend/scripts/test_fleet_views.mjs': 'FLEET_STRAT_DETAIL_20261221',
 'frontend/src/pages/Fleet.jsx': 'FLEET_STRAT_DETAIL_20261221',
 'frontend/src/pages/FleetStrategyDetail.jsx': 'FLEET_STRAT_DETAIL_20261221',
 'monitor_server/app_fleet.py': 'FLEET_STRAT_DETAIL_20261221',
 'monitor_server/pages.py': 'FLEET_STRAT_DETAIL_20261221',
 'monitor_server/test_app_fleet.py': 'FLEET_STRAT_DETAIL_20261221',
 'monitor_server/test_monitor_server.py': 'FLEET_STRAT_DETAIL_20261221'}
EDITS = {'frontend/scripts/test_fleet_views.mjs': [('  + "several can be open; the 5-second refresh keeps them open and shows the new price; Close and a second click shut it; '
                                            'Trades opens "\n',
                                            '  + "the 5-second refresh keeps it open and shows the new price; Close and a second click shut it; Trades opens "\n'),
                                           ('  click(boxes()[1]);\n'
                                            '  await until(() => panels().length === 2, "both panels");\n'
                                            '  const w = panels().find((x) => x.getAttribute("data-x") === "K/1 ?|TSG_V2");\n'
                                            '  const wt = norm(w.querySelector(\'[data-testid="fleet-x-whole"]\').textContent);\n'
                                            '  ok(wt.includes("Whole strategy: bank at +₹7,000") && wt.includes("stop at −₹7,000") && wt.includes("₹5,505 to the bank · '
                                            '₹8,495 above the stop")\n'
                                            '    && w.querySelector(\'[data-testid="fleet-x-whole"] [data-testid="fleet-x-bar"]\').getAttribute("data-pos") === '
                                            '"0.3932", `whole ${wt}`);\n'
                                            '  ok([...w.querySelectorAll(\'[data-testid="fleet-x-open"] th\')].length === 7 && '
                                            '!w.querySelector(\'[data-testid="fleet-x-closed"]\'), "a strategy with no leg bars still has the bar column, or shows '
                                            'Closed today");\n'
                                            '  ROUTES = { data: mk(101.5), [IDX]: idxAnswer };\n'
                                            '  await until(() => panels().length === 2 && norm(panels().find((x) => x.getAttribute("data-x") === "K/1 '
                                            '?|VET_V1").textContent).includes("101.50"), "the refreshed price in the open panel", 9000);\n'
                                            '  click(panels().find((x) => x.getAttribute("data-x") === "K/1 '
                                            '?|TSG_V2").querySelector(\'[data-testid="fleet-x-close"]\'));\n'
                                            '  await until(() => panels().length === 1 && panels()[0].getAttribute("data-x") === "K/1 ?|VET_V1", "Close shuts only its '
                                            'panel");\n',
                                            '  click(boxes()[1]);   // FLEET_STRAT_ONE_20261221: the next box takes the place of the open one\n'
                                            '  await until(() => panels().length === 1 && panels()[0].getAttribute("data-x") === "K/1 ?|TSG_V2", "Tigris 2\'s panel '
                                            'alone");\n'
                                            '  const w = panels()[0];\n'
                                            '  const wt = norm(w.querySelector(\'[data-testid="fleet-x-whole"]\').textContent);\n'
                                            '  ok(wt.includes("Whole strategy: bank at +₹7,000") && wt.includes("stop at −₹7,000") && wt.includes("₹5,505 to the bank · '
                                            '₹8,495 above the stop")\n'
                                            '    && w.querySelector(\'[data-testid="fleet-x-whole"] [data-testid="fleet-x-bar"]\').getAttribute("data-pos") === '
                                            '"0.3932", `whole ${wt}`);\n'
                                            '  ok([...w.querySelectorAll(\'[data-testid="fleet-x-open"] th\')].length === 7 && '
                                            '!w.querySelector(\'[data-testid="fleet-x-closed"]\'), "a strategy with no leg bars still has the bar column, or shows '
                                            'Closed today");\n'
                                            '  click(boxes()[0]);\n'
                                            '  await until(() => panels().length === 1 && panels()[0].getAttribute("data-x") === "K/1 ?|VET_V1", "Velvet\'s panel '
                                            'again");\n'
                                            '  ROUTES = { data: mk(101.5), [IDX]: idxAnswer };\n'
                                            '  await until(() => panels().length === 1 && norm(panels()[0].textContent).includes("101.50"), "the refreshed price in the '
                                            'open panel", 9000);\n'
                                            '  click(panels()[0].querySelector(\'[data-testid="fleet-x-close"]\'));\n'
                                            '  await until(() => panels().length === 0 && !p.el.querySelector(\'[data-testid="fleet-x-row"]\'), "Close shuts the '
                                            'panel");\n'
                                            '  click(boxes()[0]);\n'
                                            '  await until(() => panels().length === 1, "the panel once more");\n'),
                                           ('  const chips = [...q.el.querySelectorAll(\'[data-testid="fleet-machine"] [data-testid="fleet-x-box"]\')];\n'
                                            '  ok(chips.length === 2 && !q.el.querySelector(\'[data-testid="fleet-x-panel"]\'), `phone chips ${chips.length}`);\n',
                                            '  const chips = [...q.el.querySelectorAll(\'[data-testid="fleet-machine"] [data-testid="fleet-x-box"]\')];\n'
                                            '  // FLEET_STRAT_ONE_20261221: the box that was open when Trades was pressed is still open (TC-FLEETAPP-0052); shut it '
                                            'first\n'
                                            '  await until(() => q.el.querySelector(\'[data-testid="fleet-x-panel"]\'), "the remembered panel");\n'
                                            '  click(q.el.querySelector(\'[data-testid="fleet-x-close"]\'));\n'
                                            '  await until(() => !q.el.querySelector(\'[data-testid="fleet-x-panel"]\'), "Close on the phone");\n'
                                            '  ok(chips.length === 2 && !q.el.querySelector(\'[data-testid="fleet-x-panel"]\'), `phone chips ${chips.length}`);\n'),
                                           ('  ok(!norm(qp.querySelectorAll(\'[data-testid="fleet-x-leg"]\')[1].textContent).includes("Target"), "a leg with no target '
                                            'shows an empty Target on a phone");\n'
                                            '  q.unmount();\n'
                                            '});\n',
                                            '  ok(!norm(qp.querySelectorAll(\'[data-testid="fleet-x-leg"]\')[1].textContent).includes("Target"), "a leg with no target '
                                            'shows an empty Target on a phone");\n'
                                            '  click(qp.querySelector(\'[data-testid="fleet-x-close"]\'));\n'
                                            '  await until(() => !q.el.querySelector(\'[data-testid="fleet-x-panel"]\'), "Close before the next case");\n'
                                            '  q.unmount();\n'
                                            '});\n'
                                            '\n'
                                            '// ── FLEET_STRAT_ONE_20261221 ── (TD-312, DEF-230, DEF-231, DEF-232) one box at a time, remembered; the date; the old-app '
                                            'note ──────────\n'
                                            'await tc("TC-FLEETAPP-0052", "Only one strategy\'s legs are open at a time: a click on another box (also on another '
                                            'machine) closes the open "\n'
                                            '  + "one. The open box is remembered while the app is open, so Trades → and coming back finds it open; Close forgets it. A '
                                            'leg entered on an earlier "\n'
                                            '  + "day shows that date before its time, open or closed. A machine whose app sends no live prices says why at the top of '
                                            'the panel, with "\n'
                                            '  + "the version to update to, and has no \'Prices as…\' line", async () => {\n'
                                            '  localStorage.clear();\n'
                                            '  const NOTE = "This machine runs v12.0.106, which does not send live prices, stops and targets yet. Update its app to '
                                            'v12.0.107 or later to see them.";\n'
                                            '  const det = (key, id, name, o) => ({ key, id, name, mtm: 100, realised: 0, unrealised: 100, prices: true, asof: NOW - 2, '
                                            'whole: null, note: "",\n'
                                            '    open: [{ id: `${id}:1`, side: "SELL", name: "NIFTY 25650 CE", expiry: "22 Dec", qty: 130, entry: 97.7, entry_ts: NOW - '
                                            '3600, entry_day: "",\n'
                                            '      ltp: 90, stale: false, sl: null, tp: null, pnl: 1001, bar: null }], closed: [], ...o });\n'
                                            '  const old = det("K-1", "IC_V4", "Icefield", { prices: false, note: NOTE,\n'
                                            '    open: [{ id: "a", side: "BUY", name: "NIFTY 25150 PE", expiry: "22 Dec", qty: 130, entry: 3.85, entry_ts: NOW - 3 * '
                                            '86400, entry_day: "18 Dec",\n'
                                            '      ltp: null, stale: false, sl: null, tp: null, pnl: null, bar: null }],\n'
                                            '    closed: [{ id: "b", side: "SELL", name: "NIFTY 25450 PE", expiry: "22 Dec", qty: 130, entry: 83.2, entry_ts: NOW - '
                                            '86400, entry_day: "20 Dec",\n'
                                            '      exit: 26, exit_ts: NOW - 7200, reason: "NEXT_OPEN", pnl: 7436 }] });\n'
                                            '  const st = (name, id, detail) => ({ name, id, mtm: 100, in_trade: true, closed_trades: 0, open_legs: 1, detail });\n'
                                            '  const ms = [{ ...heroMachine("K-1", "Ravi", [[600, 500]], 200), booked: 0,\n'
                                            '    strategies: [st("Icefield", "IC_V4", old), st("Velvet", "VET_V1", det("K-1", "VET_V1", "Velvet"))] },\n'
                                            '  { ...heroMachine("K-2", "Sita", [[600, 100]], 100), booked: 0, strategies: [st("Velvet", "VET_V1", det("K-2", "VET_V1", '
                                            '"Velvet"))] }];\n'
                                            '  const data = heroData({ mtm: 300, realised: 0, unrealised: 300, booked: 0 }, ms, fleetLine);\n'
                                            '  data.data.strategies = [{ name: "Icefield", machines: 1, mtm: 100 }, { name: "Velvet", machines: 2, mtm: 200 }];\n'
                                            '  ROUTES = { data, [IDX]: idxAnswer };\n'
                                            '  const p = fresh("/fleet");\n'
                                            '  await until(() => p.el.querySelector(\'[data-testid="fleet-matrix"]\'), "the table");\n'
                                            '  const boxes = () => [...p.el.querySelectorAll(\'[data-testid="fleet-matrix"] [data-testid="fleet-x-box"]\')];\n'
                                            '  const panels = (el = p.el) => [...el.querySelectorAll(\'[data-testid="fleet-x-panel"]\')].map((x) => '
                                            'x.getAttribute("data-x"));\n'
                                            '  ok(boxes().length === 3 && panels().length === 0, `boxes ${boxes().length}, panels ${panels()}`);\n'
                                            '  click(boxes()[0]);\n'
                                            '  await until(() => panels().join() === "K-1|IC_V4", "Icefield\'s panel");\n'
                                            '  click(boxes()[1]);\n'
                                            '  await until(() => panels().join() === "K-1|VET_V1", `a second box on the same machine did not replace the first: '
                                            '${panels()}`);\n'
                                            '  click(boxes()[2]);\n'
                                            '  await until(() => panels().join() === "K-2|VET_V1", `a box on another machine did not replace the open one: '
                                            '${panels()}`);\n'
                                            '  ok(boxes().filter((b) => b.getAttribute("aria-expanded") === "true").length === 1 && '
                                            'p.el.querySelectorAll(\'[data-testid="fleet-x-row"]\').length === 1,\n'
                                            '    "more than one box is marked open");\n'
                                            '  click(boxes()[0]);\n'
                                            '  await until(() => panels().join() === "K-1|IC_V4", "Icefield\'s panel again");\n'
                                            '  const v = p.el.querySelector(\'[data-testid="fleet-x-panel"]\');\n'
                                            '  const note = v.querySelector(\'[data-testid="fleet-x-note"]\');\n'
                                            '  ok(note && norm(note.textContent) === NOTE && !v.querySelector(\'[data-testid="fleet-x-foot"]\')\n'
                                            '    && (note.compareDocumentPosition(v.querySelector(\'[data-testid="fleet-x-open"]\')) & 4) === 4, "the old-app note is '
                                            'not at the top of the panel");\n'
                                            '  const leg = [...v.querySelector(\'[data-testid="fleet-x-leg"]\').children].map((c) => norm(c.textContent));\n'
                                            '  ok(/^18 Dec \\d\\d:\\d\\d$/.test(leg[1]) && leg[3] === "—" && leg[4] === "—", `an earlier-day open leg '
                                            '${JSON.stringify(leg)}`);\n'
                                            '  const cl = [...v.querySelector(\'[data-testid="fleet-x-closed-leg"]\').children].map((c) => norm(c.textContent));\n'
                                            '  ok(/^20 Dec \\d\\d:\\d\\d → \\d\\d:\\d\\d$/.test(cl[1]), `an earlier-day closed leg ${JSON.stringify(cl)}`);\n'
                                            '  click([...v.querySelectorAll("button")].find((b) => b.textContent.startsWith("Trades")));\n'
                                            '  await until(() => p.where().startsWith("/fleet?v=trades&device=K-1"), `address ${p.where()}`);\n'
                                            '  p.unmount();\n'
                                            '  const b = fresh("/fleet");\n'
                                            '  await until(() => b.el.querySelector(\'[data-testid="fleet-x-panel"]\'), "the remembered box is not open after coming '
                                            'back from Trades");\n'
                                            '  ok(panels(b.el).join() === "K-1|IC_V4", `remembered ${panels(b.el)}`);\n'
                                            '  click(b.el.querySelector(\'[data-testid="fleet-x-close"]\'));\n'
                                            '  await until(() => panels(b.el).length === 0, "Close");\n'
                                            '  b.unmount();\n'
                                            '  const c = fresh("/fleet");\n'
                                            '  await until(() => c.el.querySelector(\'[data-testid="fleet-matrix"]\'), "the table");\n'
                                            '  ok(panels(c.el).length === 0, "a closed box came back");\n'
                                            '  click(c.el.querySelectorAll(\'[data-testid="fleet-matrix"] [data-testid="fleet-x-box"]\')[1]);\n'
                                            '  await until(() => panels(c.el).join() === "K-1|VET_V1", "Velvet");\n'
                                            '  const vt = c.el.querySelector(\'[data-testid="fleet-x-panel"]\');\n'
                                            '  ok(!vt.querySelector(\'[data-testid="fleet-x-note"]\') && '
                                            'norm(vt.querySelector(\'[data-testid="fleet-x-foot"]\').textContent).startsWith("Prices as this machine reported them at '
                                            '")\n'
                                            '    && /^\\d\\d:\\d\\d$/.test(norm(vt.querySelector(\'[data-testid="fleet-x-leg"]\').children[1].textContent)), "a machine '
                                            'with prices shows a note, or a date on a leg of today");\n'
                                            '  click(vt.querySelector(\'[data-testid="fleet-x-close"]\'));\n'
                                            '  await until(() => panels(c.el).length === 0, "Close at the end");\n'
                                            '  c.unmount();\n'
                                            '});\n')],
 'frontend/src/pages/Fleet.jsx': [('const boxBtn = { background: "transparent", border: 0, font: "inherit", color: "inherit", cursor: "pointer", textAlign: "inherit" '
                                   '};\n'
                                   'function MachineCard({ m, now, go, open, toggle }) {\n',
                                   'const boxBtn = { background: "transparent", border: 0, font: "inherit", color: "inherit", cursor: "pointer", textAlign: "inherit" '
                                   '};\n'
                                   '/* ── FLEET_STRAT_ONE_20261221 ── (DEF-232) the open strategy box, kept in memory while the app is open (the page stores nothing in\n'
                                   '   the browser, TC-FLEETAPP-0010): Trades → and Back, or another Fleet tab and back, finds the same box open. */\n'
                                   'let openBox = "";\n'
                                   '\n'
                                   'function MachineCard({ m, now, go, open, toggle }) {\n'),
                                  ('  const [open, setOpen] = useState({});   // ── FLEET_STRAT_DETAIL_20261221 ── the open strategy boxes: { "<machine key>|<strategy '
                                   'id>": true }\n'
                                   '  const toggle = useCallback((k) => setOpen((o) => { const n = { ...o }; if (n[k]) delete n[k]; else n[k] = true; return n; }), '
                                   '[]);\n',
                                   '  // ── FLEET_STRAT_DETAIL_20261221 ── the open strategy box: { "<machine key>|<strategy id>": true }\n'
                                   '  // ── FLEET_STRAT_ONE_20261221 ── (TD-312) one at a time: opening a box closes the one that was open; `openBox` remembers it\n'
                                   '  const [open, setOpen] = useState(() => (openBox ? { [openBox]: true } : {}));\n'
                                   '  const toggle = useCallback((k) => setOpen((o) => { openBox = o[k] ? "" : k; return openBox ? { [openBox]: true } : {}; }), '
                                   '[]);\n')],
 'frontend/src/pages/FleetStrategyDetail.jsx': [('const barNote = (b) => `${b.left === "entry" ? "from entry · " : ""}${b.text}`;\n\n',
                                                 'const barNote = (b) => `${b.left === "entry" ? "from entry · " : ""}${b.text}`;\n'
                                                 "/* ── FLEET_STRAT_ONE_20261221 ── (DEF-231) a leg entered on an earlier day carries that date (the portal's "
                                                 '`entry_day`: "18 Dec") */\n'
                                                 'const entered = (v) => (v.entry_ts ? `${v.entry_day ? `${v.entry_day} ` : ""}${hm(v.entry_ts)}` : "—");\n'
                                                 "/* (DEF-230) why the legs have no price: the portal's `note` (the machine's app version and what to update to) */\n"
                                                 'const OLD_APP = "This machine\'s app does not send live prices, stops and targets yet: update it to the latest '
                                                 'version";\n'
                                                 '\n'),
                                                ('      </div>\n'
                                                 '\n'
                                                 '      {w && (\n'
                                                 '        <div data-testid="fleet-x-whole" style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "6px '
                                                 '12px", fontSize: 12.5,\n',
                                                 '      </div>\n'
                                                 '\n'
                                                 '      {open.length > 0 && !d.prices && (   /* ── FLEET_STRAT_ONE_20261221 ── (DEF-230) above the legs, so "—" does not '
                                                 'read as a stopped feed */\n'
                                                 '        <div data-testid="fleet-x-note" style={{ fontSize: 12.5, color: colors.warning, background: '
                                                 'alpha(colors.warning, 8),\n'
                                                 '          border: `1px solid ${alpha(colors.warning, 28)}`, borderRadius: 8, padding: "7px 10px", margin: "0 0 10px" '
                                                 '}}>\n'
                                                 '          {d.note || OLD_APP}\n'
                                                 '        </div>\n'
                                                 '      )}\n'
                                                 '\n'
                                                 '      {w && (\n'
                                                 '        <div data-testid="fleet-x-whole" style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "6px '
                                                 '12px", fontSize: 12.5,\n'),
                                                ('                <td style={td}>{v.entry_ts ? hm(v.entry_ts) : "—"}</td>\n',
                                                 '                <td style={td}>{entered(v)}</td>\n'),
                                                ('                {pair("Entered", v.entry_ts ? hm(v.entry_ts) : "—")}{pair("Entry", px(v.entry))}\n',
                                                 '                {pair("Entered", entered(v))}{pair("Entry", px(v.entry))}\n'),
                                                ('                {pair("In → out", `${v.entry_ts ? hm(v.entry_ts) : "—"} → ${v.exit_ts ? hm(v.exit_ts) : "—"}`)}\n',
                                                 '                {pair("In → out", `${entered(v)} → ${v.exit_ts ? hm(v.exit_ts) : "—"}`)}\n'),
                                                ('                  <td style={tdc}>{v.entry_ts ? hm(v.entry_ts) : "—"} → {v.exit_ts ? hm(v.exit_ts) : "—"}</td>\n',
                                                 '                  <td style={tdc}>{entered(v)} → {v.exit_ts ? hm(v.exit_ts) : "—"}</td>\n'),
                                                ('      {open.length > 0 && (\n'
                                                 '        <div style={{ ...dim, marginTop: spacing.sm }} data-testid="fleet-x-foot">\n'
                                                 '          {d.prices ? `Prices as this machine reported them at ${d.asof ? hms(d.asof) : "—"} · sent every 5 s in '
                                                 'market hours`\n'
                                                 '            : "This machine\'s app does not send live prices, stops and targets yet: update it to the latest '
                                                 'version"}\n',
                                                 '      {open.length > 0 && d.prices && (\n'
                                                 '        <div style={{ ...dim, marginTop: spacing.sm }} data-testid="fleet-x-foot">\n'
                                                 '          {`Prices as this machine reported them at ${d.asof ? hms(d.asof) : "—"} · sent every 5 s in market '
                                                 'hours`}\n')],
 'monitor_server/app_fleet.py': [('                           "detail": pages.strategy_detail(d["key"], s, r, legs.get(d["key"]) or [])\n',
                                  '                           "detail": pages.strategy_detail(d["key"], s, r, legs.get(d["key"]) or [], d.get("app_version"))   # ── '
                                  'FLEET_STRAT_ONE_20261221 ── its version, for the note\n')],
 'monitor_server/pages.py': [('.xf{font-size:11px;color:var(--faint);margin:8px 0 0}\n'
                              '.mrow .cells a.cx{color:inherit;text-decoration:none;border-radius:8px;padding:4px '
                              '8px;font-size:12px;font-variant-numeric:tabular-nums}\n',
                              '.xf{font-size:11px;color:var(--faint);margin:8px 0 0}\n'
                              '.xw{font-size:12.5px;color:var(--amb);background:rgba(255,210,63,.08);border:1px solid rgba(255,210,63,.28);border-radius:8px;padding:7px '
                              '10px;margin:0 0 10px}\n'
                              '.mrow .cells a.cx{color:inherit;text-decoration:none;border-radius:8px;padding:4px '
                              '8px;font-size:12px;font-variant-numeric:tabular-nums}\n'),
                             ('_MON = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")\n'
                              'X_MAX = 12\n'
                              '_X_SID = re.compile(r"^[A-Za-z0-9_]{1,24}$")\n',
                              '_MON = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")\n'
                              'X_MAX = 1   # ── FLEET_STRAT_ONE_20261221 ── (TD-312) one strategy open at a time: the next box closes the one before\n'
                              'PRICES_FROM = "12.0.107"   # the first app version whose report carries live prices, stops and targets\n'
                              '_X_SID = re.compile(r"^[A-Za-z0-9_]{1,24}$")\n'),
                             ('def strategy_detail(key: str, snap: Optional[Dict[str, Any]], row: Dict[str, Any], legs: Iterable[Dict[str, Any]]) -> Dict[str, Any]:\n',
                              'def _entry_day(ts: Any, day: Any) -> str:\n'
                              '    """── FLEET_STRAT_ONE_20261221 ── (DEF-231) "18 Dec" for a leg entered on a day other than `day` (carried overnight), else ""."""\n'
                              '    try:\n'
                              '        d = datetime.fromtimestamp(float(ts), IST)\n'
                              '    except Exception:\n'
                              '        return ""\n'
                              '    return "" if d.strftime("%Y-%m-%d") == str(day) else f"{d.day} {d:%b}"\n'
                              '\n'
                              '\n'
                              'def _no_prices_note(app_version: Any) -> str:\n'
                              '    """── FLEET_STRAT_ONE_20261221 ── (DEF-230) why a machine\'s legs have no price: its app is older than PRICES_FROM. Said with the\n'
                              '    version it runs, at the top of the panel, so "—" does not read as a price feed that stopped."""\n'
                              '    v = str(app_version or "").strip()\n'
                              '    return ((f"This machine runs v{v}, which does not send live prices, stops and targets yet. " if v\n'
                              '             else "This machine\'s app does not send live prices, stops and targets yet. ")\n'
                              '            + f"Update its app to v{PRICES_FROM} or later to see them.")\n'
                              '\n'
                              '\n'
                              'def strategy_detail(key: str, snap: Optional[Dict[str, Any]], row: Dict[str, Any], legs: Iterable[Dict[str, Any]],\n'
                              '                    app_version: Any = None) -> Dict[str, Any]:\n'),
                             ('    sid = str(row.get("id") or "")\n    opn, closed = [], []\n',
                              '    sid = str(row.get("id") or "")\n'
                              '    day = str((snap or {}).get("day") or data.get("day") or now_ist_day(time.time()))   # ── FLEET_STRAT_ONE_20261221 ── a leg from an '
                              'earlier day shows its date\n'
                              '    opn, closed = [], []\n'),
                             ('                             "qty": qty, "entry": entry, "entry_ts": lg.get("entry_ts")}\n',
                              '                             "qty": qty, "entry": entry, "entry_ts": lg.get("entry_ts"), "entry_day": _entry_day(lg.get("entry_ts"), '
                              'day)}\n'),
                             ('            "prices": marks is not None, "asof": (snap or {}).get("ts")}\n',
                              '            "prices": marks is not None, "asof": (snap or {}).get("ts"),\n'
                              '            "note": "" if marks is not None or not opn else _no_prices_note(app_version)}   # ── FLEET_STRAT_ONE_20261221 ──\n'),
                             ('    return out[:X_MAX]\n'
                              '\n'
                              '\n'
                              'def _x_toggled(xs: List[str], item: str) -> List[str]:\n'
                              '    return [x for x in xs if x != item] if item in xs else (list(xs) + [item])[-X_MAX:]\n',
                              '    return out[-X_MAX:]   # ── FLEET_STRAT_ONE_20261221 ── the last one asked for\n'
                              '\n'
                              '\n'
                              'def _x_toggled(xs: List[str], item: str) -> List[str]:\n'
                              '    return [] if item in xs else [item]   # ── FLEET_STRAT_ONE_20261221 ── opening a box closes the one that was open\n'),
                             ('    return f"{v:,.2f}" if v is not None else "—"\n\n',
                              '    return f"{v:,.2f}" if v is not None else "—"\n'
                              '\n'
                              '\n'
                              'def _entered(v: Dict[str, Any]) -> str:\n'
                              '    """── FLEET_STRAT_ONE_20261221 ── (DEF-231) when a leg was entered: the time, with the date before it for an earlier day."""\n'
                              '    if not v.get("entry_ts"):\n'
                              '        return "—"\n'
                              '    return (f\'{e(v["entry_day"])} \' if v.get("entry_day") else "") + hm(v["entry_ts"])\n'
                              '\n'),
                             ('                f\'<td data-l="Entered">{hm(v["entry_ts"]) if v["entry_ts"] else "—"}</td><td data-l="Entry">{_px(v["entry"])}</td>\'\n',
                              '                f\'<td data-l="Entered">{_entered(v)}</td><td data-l="Entry">{_px(v["entry"])}</td>\'\n'),
                             ('                f\'<td data-l="In → out">{hm(v["entry_ts"]) if v["entry_ts"] else "—"} → {hm(v["exit_ts"]) if v["exit_ts"] else '
                              '"—"}</td>\'\n',
                              '                f\'<td data-l="In → out">{_entered(v)} → {hm(v["exit_ts"]) if v["exit_ts"] else "—"}</td>\'\n'),
                             ('    if n_open:\n'
                              '        foot = (\'<div class="xf">\' + (f\'Prices as this machine reported them at {hms(d["asof"])} · sent every 5 s in market hours\'\n'
                              '                                      if d["prices"] else "This machine\'s app does not send live prices, stops and targets yet: update '
                              'it to the latest version") + \'</div>\')\n'
                              '    return f\'<div class="xd" data-x="{e(d["key"])}|{e(d["id"])}">{head}{whole}{body}{foot}</div>\'\n',
                              '    if n_open and d["prices"]:\n'
                              '        foot = f\'<div class="xf">Prices as this machine reported them at {hms(d["asof"])} · sent every 5 s in market hours</div>\'\n'
                              '    note = f\'<div class="xw">{e(d["note"])}</div>\' if d.get("note") else ""   # ── FLEET_STRAT_ONE_20261221 ── (DEF-230) above the '
                              'legs, not under them\n'
                              '    return f\'<div class="xd" data-x="{e(d["key"])}|{e(d["id"])}">{head}{note}{whole}{body}{foot}</div>\'\n'),
                             ('                panels.append(_detail_html(strategy_detail(key, m["s"], r, (legs or {}).get(key) or []), xhref[c]))\n',
                              '                panels.append(_detail_html(strategy_detail(key, m["s"], r, (legs or {}).get(key) or [], d.get("app_version")), '
                              'xhref[c]))\n')],
 'monitor_server/test_app_fleet.py': [('\nuv.should_exit = True\n',
                                       '\n'
                                       '# ── FLEET_STRAT_ONE_20261221 ── (DEF-230, DEF-231) the note for a machine on an older app, and the date on an earlier-day leg\n'
                                       '_xsn_old = {k: (dict(v, data={a: b for a, b in v["data"].items() if a != "marks"}) if k == _xk else v) for k, v in '
                                       '_xsn.items()}\n'
                                       '_xlegs_old = {_xk: [dict(lg, entry_ts=int(_xnow) - 3 * 86400) for lg in _xlegs[_xk] if lg.get("id") == "LIVE:x1"]}\n'
                                       '_xver = next(d for d in _xdv if d["key"] == _xk).get("app_version")\n'
                                       '_xfo = app_fleet.facts(user, _xdv, _xsn_old, {}, _xnow, _xday, legs=_xlegs_old)\n'
                                       '_xdo = next(x for x in next(m for m in _xfo["machines"] if m["key"] == _xk)["strategies"] if x["name"] == "Velvet")["detail"]\n'
                                       'check("TC-MONSRV-0199 the app\'s Fleet data carries the panel\'s note for a machine whose app sends no live prices (with "\n'
                                       '      "the version that machine runs) and, on a leg entered on an earlier day, that date; with prices the note is empty",\n'
                                       '      _xver and _xdo["prices"] is False and _xdo["note"].startswith(f"This machine runs v{_xver}, which does not send live '
                                       'prices")\n'
                                       '      and _xdo["note"].endswith("Update its app to v12.0.107 or later to see them.")\n'
                                       '      and _xdo["open"][0]["ltp"] is None and re.fullmatch(r"\\d{1,2} [A-Z][a-z]{2}", _xdo["open"][0]["entry_day"]) is not None\n'
                                       '      and _xd["note"] == "" and _xd["open"][0]["entry_day"] == "",\n'
                                       '      (_xver, _xdo.get("note"), _xdo["open"][0].get("entry_day")))\n'
                                       '\n'
                                       'uv.should_exit = True\n')],
 'monitor_server/test_monitor_server.py': [('x0, x1 = xp([]), xp(["K-2|VET_V1", "K-2|TSG_V2", "K-2|TMA_V2"])\n',
                                            'x0, x1 = xp([]), xp(["K-2|VET_V1"])   # FLEET_STRAT_ONE_20261221 (TD-312): one box open at a time\n'
                                            'x1t, x1m, x3 = xp(["K-2|TSG_V2"]), xp(["K-2|TMA_V2"]), xp(["K-2|VET_V1", "K-2|TSG_V2", "K-2|TMA_V2"])\n'),
                                           ('      "its card on a phone), in the table\'s column order, several at once; the open box is marked and its link closes "\n'
                                            '      "it; the open boxes are in the page address (x), which the chart\'s chips keep and which keeps the chart\'s choices; '
                                            '"\n',
                                            '      "its card on a phone); the open box is marked and its link closes "\n'
                                            '      "it; the open box is in the page address (x), which the chart\'s chips keep and which keeps the chart\'s choices; '
                                            '"\n'),
                                           ('      and _xa(x1, "Velvet")[1:] == ("/?m=K-2&amp;ix=NIFTY%2CBANKNIFTY&amp;x=K-2%7CTSG_V2&amp;x=K-2%7CTMA_V2", "Close")\n'
                                            '      and "sel" in _xa(x1, "Velvet")[0].split()\n'
                                            '      and _xpan == ["K-2|TSG_V2", "K-2|TMA_V2", "K-2|VET_V1"] and _xrow.group(1) == str(len(re.findall(r"<th[ >]", '
                                            '_xmx(x1)[:_xmx(x1).index("</tr>")])))\n'
                                            '      and re.findall(r\'<div class="xd" data-x="([^"]*)">\', _xml(x1)) == _xpan\n'
                                            '      and \'<a class="cx h-n3 sel" data-live-nav href=\' in _xml(x1).replace("h-n4", "h-n3").replace("h-n2", '
                                            '"h-n3").replace("h-n1", "h-n3")\n'
                                            '      and \'data-index="BANKNIFTY" aria-pressed="true" '
                                            'href="/?m=K-2&amp;x=K-2%7CVET_V1&amp;x=K-2%7CTSG_V2&amp;x=K-2%7CTMA_V2"\' in x1\n',
                                            '      and _xa(x1, "Velvet")[1:] == ("/?m=K-2&amp;ix=NIFTY%2CBANKNIFTY", "Close")\n'
                                            '      and "sel" in _xa(x1, "Velvet")[0].split()\n'
                                            '      and _xpan == ["K-2|VET_V1"] and _xrow.group(1) == str(len(re.findall(r"<th[ >]", '
                                            '_xmx(x1)[:_xmx(x1).index("</tr>")])))\n'
                                            '      and re.findall(r\'<div class="xd" data-x="([^"]*)">\', _xml(x1)) == _xpan\n'
                                            '      and \'<a class="cx h-n3 sel" data-live-nav href=\' in _xml(x1).replace("h-n4", "h-n3").replace("h-n2", '
                                            '"h-n3").replace("h-n1", "h-n3")\n'
                                            '      and \'data-index="BANKNIFTY" aria-pressed="true" href="/?m=K-2&amp;x=K-2%7CVET_V1"\' in x1\n'),
                                           ('      and "Whole strategy: bank at" in x1 and "₹5,505 to the bank · ₹8,495 above the stop" in x1\n'
                                            '      and all(" style=" not in h and "<script" not in h for h in (_xmx(x1), _xml(x1)))\n'
                                            '      and "Click a strategy box for its legs" in x0 and "Click a machine for its positions" not in x0,\n'
                                            '      (_xpan, _xa(x0, "Velvet"), _xa(x1, "Velvet"), _xrow and _xrow.group(1), _xv[:1500]))\n'
                                            '_xtma = x1[x1.index(\'<div class="xd" data-x="K-2|TMA_V2">\'):]\n'
                                            '_xtma = _xtma[:_xtma.index(\'<div class="xd"\', 10)]\n'
                                            'x_noprice = pages.fleet_page(U, x_devs, {"K-2": {"day": _hday, "ts": _hnow, "market_open": 1, "data": {"totals": '
                                            'x_snap["data"]["totals"], "rows": x_rows}}},\n'
                                            '                             {}, _hnow, _hday, "Telegram", series={}, indices=h_ix, picks=pages.hero_picks([], None, '
                                            'x_devs, ["K-2|VET_V1"]),\n'
                                            '                             legs={"K-2": x_legs})\n'
                                            'check("TC-MONSRV-0192 the open boxes in the address are checked: a machine not in the fleet, a strategy id that is not an '
                                            'id, "\n'
                                            '      "a repeat or more than twelve are dropped; a machine key with odd characters works; a box of a strategy the "\n'
                                            '      "machine no longer reports opens nothing; a strategy with no legs of today says so, one with closed legs only "\n'
                                            '      "opens to Closed today alone; a machine on an older app "\n'
                                            '      "(no marks) shows its legs with — for the price and says the app needs updating",\n'
                                            '      pages.x_picks(["K-2|VET_V1", "NOPE|VET_V1", "K-2|bad id", "K-2|VET_V1", "K-2", "|X", "K/1 ?|IC_V4"], x_devs) == '
                                            '["K-2|VET_V1", "K/1 ?|IC_V4"]\n'
                                            '      and len(pages.x_picks([f"K-2|S{i}" for i in range(30)], x_devs)) == 12\n',
                                            '      and "Whole strategy: bank at" in x1t and "₹5,505 to the bank · ₹8,495 above the stop" in x1t\n'
                                            '      and all(" style=" not in h and "<script" not in h for h in (_xmx(x1), _xml(x1)))\n'
                                            '      and "Click a strategy box for its legs" in x0 and "Click a machine for its positions" not in x0,\n'
                                            '      (_xpan, _xa(x0, "Velvet"), _xa(x1, "Velvet"), _xrow and _xrow.group(1), _xv[:1500]))\n'
                                            '_xtma = x1m[x1m.index(\'<div class="xd" data-x="K-2|TMA_V2">\'):]\n'
                                            '_xtma = _xtma[:_xtma.index(\'<div class="xd"\', 10)]\n'
                                            'x_noprice = pages.fleet_page(U, x_devs, {"K-2": {"day": _hday, "ts": _hnow, "market_open": 1, "data": {"totals": '
                                            'x_snap["data"]["totals"], "rows": x_rows}}},\n'
                                            '                             {}, _hnow, _hday, "Telegram", series={}, indices=h_ix, picks=pages.hero_picks([], None, '
                                            'x_devs, ["K-2|VET_V1"]),\n'
                                            '                             legs={"K-2": x_legs})\n'
                                            'check("TC-MONSRV-0192 the open box in the address is checked: a machine not in the fleet and a strategy id that is not an '
                                            'id "\n'
                                            '      "are dropped, and of several the last one counts; a machine key with odd characters works; a box of a strategy the "\n'
                                            '      "machine no longer reports opens nothing; a strategy with no legs of today says so, one with closed legs only "\n'
                                            '      "opens to Closed today alone; a machine on an older app "\n'
                                            '      "(no marks) shows its legs with — for the price and says the app needs updating",\n'
                                            '      pages.x_picks(["K-2|VET_V1", "NOPE|VET_V1", "K-2|bad id", "K-2|VET_V1", "K-2", "|X", "K/1 ?|IC_V4"], x_devs) == ["K/1 '
                                            '?|IC_V4"]\n'
                                            '      and pages.x_picks(["K/1 ?|IC_V4", "K-2|VET_V1", "NOPE|VET_V1", "K-2|bad id"], x_devs) == ["K-2|VET_V1"]\n'
                                            '      and pages.x_picks([f"K-2|S{i}" for i in range(30)], x_devs) == ["K-2|S29"]\n'),
                                           ('      (pages.x_picks(["K-2|VET_V1", "NOPE|VET_V1", "K-2|bad id", "K/1 ?|IC_V4"], x_devs), _xtma[:600]))\n'
                                            "# the store and the route: today's legs by machine, and the page the server sends for an address with x\n",
                                            '      (pages.x_picks(["K-2|VET_V1", "NOPE|VET_V1", "K-2|bad id", "K/1 ?|IC_V4"], x_devs), _xtma[:600]))\n'
                                            '# ── FLEET_STRAT_ONE_20261221 ── (TD-312, DEF-230, DEF-231) one box at a time; the date on a leg from an earlier day; the '
                                            'old-app note\n'
                                            '_x3 = re.findall(r\'<div class="xd" data-x="([^"]*)">\', x3)\n'
                                            '_yl = [_xl(21, "IC_V4", "NIFTY26D2225650CE", True, 130, 97.7, _xt(9, 18), sl=195.4),\n'
                                            '       _xl(22, "IC_V4", "NIFTY26D2225150PE", False, 130, 3.85, _xt(9, 18) - 3 * 86400),\n'
                                            '       _xl(23, "IC_V4", "NIFTY26D2225450PE", True, 130, 83.2, _xt(9, 18) - 86400, open=False, exit=26.0, exit_ts=_xt(9, '
                                            '16), reason="NEXT_OPEN", gross=7436.0),\n'
                                            '       _xl(24, "IC_V4", "NIFTY26D2225650PE", True, 130, 95.17, _xt(9, 18), open=False, exit=137.35, exit_ts=_xt(10, 15), '
                                            'reason="SL", gross=-5483.0)]\n'
                                            '_ysn = lambda **k: {"day": _hday, "ts": _hnow - 2, "market_open": 1, "data": dict({"totals": {}, "rows": x_rows}, **k)}   # '
                                            'noqa: E731\n'
                                            '_yd = pages.strategy_detail("K-2", _ysn(marks={"LIVE:21": [90.0, 0], "LIVE:22": [4.0, 0]}), x_rows[1], _yl, "12.0.107")\n'
                                            '_yo = pages.strategy_detail("K-2", _ysn(), x_rows[1], _yl, "12.0.106")\n'
                                            '_yu = pages.strategy_detail("K-2", _ysn(), x_rows[1], _yl)\n'
                                            '_yc = pages.strategy_detail("K-2", _ysn(), x_rows[3], x_legs, "12.0.106")\n'
                                            '_yh, _yoh = pages._detail_html(_yd, "/"), pages._detail_html(_yo, "/")\n'
                                            'check("TC-MONSRV-0196 a leg entered on an earlier day shows that date before its time, open or closed today (carried "\n'
                                            '      "overnight: \'14 Jan 09:18 → 09:16\'); a leg entered today shows the time alone",\n'
                                            '      [(v["name"], v["entry_day"]) for v in _yd["open"]] == [("NIFTY 25150 PE", "12 Jan"), ("NIFTY 25650 CE", "")]\n'
                                            '      and [(v["name"], v["entry_day"]) for v in _yd["closed"]] == [("NIFTY 25450 PE", "14 Jan"), ("NIFTY 25650 PE", "")]\n'
                                            '      and \'<td data-l="Entered">12 Jan 09:18</td>\' in _yh and \'<td data-l="Entered">09:18</td>\' in _yh\n'
                                            '      and \'<td data-l="In → out">14 Jan 09:18 → 09:16</td>\' in _yh and \'<td data-l="In → out">09:18 → 10:15</td>\' in '
                                            '_yh,\n'
                                            '      (_yd["open"], _yd["closed"]))\n'
                                            'check("TC-MONSRV-0197 only one strategy\'s legs are open at a time: an address with several x opens the last one alone, an '
                                            '"\n'
                                            '      "open box\'s link closes it, and every other box\'s link opens that box in its place (never two)",\n'
                                            '      _x3 == ["K-2|TMA_V2", "K-2|TMA_V2"] and pages.X_MAX == 1\n'
                                            '      and pages._x_toggled(["K-2|VET_V1"], "K-2|TSG_V2") == ["K-2|TSG_V2"] and pages._x_toggled(["K-2|VET_V1"], '
                                            '"K-2|VET_V1") == []\n'
                                            '      and pages._x_toggled([], "K-2|VET_V1") == ["K-2|VET_V1"]\n'
                                            '      and _xa(x1, "Tigris 2")[1:] == ("/?m=K-2&amp;ix=NIFTY%2CBANKNIFTY&amp;x=K-2%7CTSG_V2", "Show")\n'
                                            '      and _xa(x3, "Velvet")[1:] == ("/?m=K-2&amp;ix=NIFTY%2CBANKNIFTY&amp;x=K-2%7CVET_V1", "Show")\n'
                                            '      and not re.search(r\'href="[^"]*(?:\\?|amp;)x=[^"]*amp;x=\', x1 + x3),\n'
                                            '      (_x3, _xa(x1, "Tigris 2"), _xa(x3, "Velvet")))\n'
                                            'check("TC-MONSRV-0198 a machine whose app sends no live prices says why at the top of the panel, before the legs: the "\n'
                                            '      "version it runs and the version to update to; with prices there is no such note and the last line says when "\n'
                                            '      "they were reported; a strategy with closed legs only has no note",\n'
                                            '      _yo["note"] == "This machine runs v12.0.106, which does not send live prices, stops and targets yet. Update its app '
                                            'to v12.0.107 or later to see them."\n'
                                            '      and _yu["note"] == "This machine\'s app does not send live prices, stops and targets yet. Update its app to v12.0.107 '
                                            'or later to see them."\n'
                                            '      and _yd["note"] == "" and _yc["note"] == "" and pages.PRICES_FROM == "12.0.107"\n'
                                            '      and \'<div class="xw">This machine runs v12.0.106, which does not send\' in _yoh\n'
                                            '      and _yoh.index(\'<div class="xw">\') < _yoh.index("<th>OPEN LEGS</th>") and \'class="xf"\' not in _yoh\n'
                                            '      and \'class="xw"\' not in _yh and "Prices as this machine reported them at" in _yh\n'
                                            '      and \'class="xw"\' not in pages._detail_html(_yc, "/")\n'
                                            '      and ".xw{font-size:12.5px;color:var(--amb)" in pages.CSS,\n'
                                            '      (_yo["note"], _yu["note"], _yoh[:400]))\n'
                                            "# the store and the route: today's legs by machine, and the page the server sends for an address with x\n")]}
NEW = {}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_fleet_strat_one.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/monitor", "monitor_server", "frontend/scripts/test_fleet_page.mjs", "frontend/scripts/test_fleet_views.mjs", "frontend/scripts/test_fleet_sounds.mjs"]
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
    home = tempfile.mkdtemp(prefix="fleet_strat_one_")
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
