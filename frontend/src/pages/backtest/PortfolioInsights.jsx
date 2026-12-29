// frontend/src/pages/backtest/PortfolioInsights.jsx
//
// ── PF_LOTS_DIAL_20261219 ── (TD-303) two tabs of Backtest → Portfolio.
//   PeriodsTab    the old Monthly tab, now by day / week / month / quarter / year /
//                 financial year / DTE (PF_DTE_PERIODS_20261219, in place of weekday):
//                 the scoreboard, then one row a period.
//   DrawdownsTab  every fall of the combined curve from a high, the worst
//                 stretches of 1 week … 1 year, and the red-day runs.
// All figures come from the composed `pf` through portfolioStats.js, so they
// follow the basis (tax) and the sizing (as run / set lots / shared equity) shown.
import React, { useMemo, useState } from "react";
import { PERIOD_UNITS, unitNoun, periodTable, periodLabel, drawdownEpisodes, rollingWindows, dayStreaks, DTE_UNKNOWN,
         dayLabel, istDayOf } from "./portfolioStats";

// A share that is not quite all (or not quite none) never prints as 100% (or 0%).
const pct0 = (v) => { const r = Math.round(v); return `${v < 100 && r >= 100 ? 99 : v > 0 && r <= 0 ? 1 : r}%`; };
const UNIT_KEY = "scalp.portfolio.periodUnit";
const readUnit = () => {
  try {
    const u0 = localStorage.getItem(UNIT_KEY);
    const u = u0 === "weekday" ? "dte" : u0;             // ── PF_DTE_PERIODS_20261219 ── DTE took Weekday's place
    return PERIOD_UNITS.some(([k]) => k === u) ? u : "month";
  } catch { return "month"; }
};

function Pills({ c, items, value, onPick, testid }) {
  return (
    <span data-testid={testid} style={{ display: "inline-flex", gap: 4, flexWrap: "wrap" }}>
      {items.map(([k, label]) => (
        <button key={k} type="button" data-testid={`${testid}-${k}`} onClick={() => onPick(k)}
          style={{ padding: "4px 10px", borderRadius: 6, fontSize: 11.5, cursor: "pointer", fontWeight: value === k ? 700 : 500,
                   border: `1px solid ${value === k ? c.primary : c.border.light}`,
                   background: value === k ? c.primaryBg : "transparent",
                   color: value === k ? c.text.primary : c.text.secondary }}>{label}</button>
      ))}
    </span>
  );
}

export function PeriodsTab({ ui, pf }) {
  const { c, spacing, typography, pnlStyle, Card, money, StratChip } = ui;
  const [unit, setUnit] = useState(readUnit);
  const [show, setShow] = useState("all");                 // all | red
  const [order, setOrder] = useState("old");               // old | new | worst
  const pickUnit = (u) => { setUnit(u); try { localStorage.setItem(UNIT_KEY, u); } catch { /* storage unavailable */ } };
  const table = useMemo(() => periodTable(pf, unit), [pf, unit]);
  const isDte = unit === "dte";   // ── PF_DTE_PERIODS_20261219 ── no scoreboard, no filters: one row a DTE
  const rows = useMemo(() => {
    let r = table.rows;
    if (isDte) return r;                                    // 0 DTE first, Unknown last
    if (show === "red") r = r.filter((x) => x.traded && x.total < 0);
    if (order === "new") r = [...r].reverse();
    else if (order === "worst") r = [...r].sort((a, b) => a.total - b.total);
    return r;
  }, [table, show, order, isDte]);
  const noun = unitNoun(unit);
  const cols = [...table.stats.per, table.stats.combined];
  const cell = { padding: "8px 10px", textAlign: "right", ...typography.mono, whiteSpace: "nowrap" };
  const lab = { padding: "8px 10px", fontSize: 12, color: c.text.secondary, whiteSpace: "nowrap" };
  const head = { padding: "9px 10px", textAlign: "right", borderBottom: `2px solid ${c.border.light}`, background: c.bg.tertiary, position: "sticky", top: 0 };
  const anyIdle = cols.some((x) => x.idle > 0);
  const kl = (k) => periodLabel(k, unit);
  const score = [
    [`Green ${noun}`, (x) => <span style={{ color: c.profit, fontWeight: 700 }}>{x.green}</span>],
    [`Red ${noun}`, (x) => <span style={{ color: c.loss, fontWeight: 700 }}>{x.red}</span>],
    ["% green", (x) => (x.pctGreen == null ? "—" : (
      <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
        <span style={{ width: 54, height: 6, borderRadius: 3, background: c.loss, overflow: "hidden", display: "inline-block" }}>
          <span style={{ display: "block", height: 6, width: `${x.pctGreen}%`, background: c.profit }} />
        </span>{pct0(x.pctGreen)}
      </span>))],
    ["Longest red run", (x) => (x.maxRedRun ? <span title={`${kl(x.redRunFrom)} → ${kl(x.redRunTo)}`}>{x.maxRedRun}</span> : "0")],
    ["Worst", (x) => (x.worst ? <span title={kl(x.worst.k)} style={pnlStyle(x.worst.v)}>{money(x.worst.v)}</span> : "—")],
    ["Best", (x) => (x.best ? <span title={kl(x.best.k)} style={pnlStyle(x.best.v)}>{money(x.best.v)}</span> : "—")],
    ["Average", (x) => (x.avg == null ? "—" : <span style={pnlStyle(x.avg)}>{money(Math.round(x.avg))}</span>)],
    ["Average green", (x) => (x.avgGreen == null ? "—" : <span style={{ color: c.profit }}>{money(Math.round(x.avgGreen))}</span>)],
    ["Average red", (x) => (x.avgRed == null ? "—" : <span style={{ color: c.loss }}>{money(Math.round(x.avgRed))}</span>)],
    ...(anyIdle ? [[`No-trade ${noun}`, (x) => <span style={{ color: c.text.muted }}>{x.idle}</span>]] : []),
  ];
  return (
    <Card elevated style={{ padding: spacing.lg }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: spacing.md }}>
        <span style={{ ...typography.label, color: c.text.muted }}>{pf.anyTaxed ? "Net P&L after tax" : "Net P&L"} by</span>
        <Pills c={c} items={PERIOD_UNITS} value={unit} onPick={pickUnit} testid="pf-period-unit" />
      </div>
      {!isDte && (
        <div style={{ overflowX: "auto" }}>
          <table data-testid="pf-period-stats" style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium, marginBottom: spacing.lg,
            border: `1px solid ${c.border.light}`, borderRadius: 8 }}>
            <thead style={{ background: c.bg.tertiary }}>
              <tr>
                <th style={{ padding: "9px 10px", textAlign: "left", ...typography.label, color: c.text.muted, borderBottom: `2px solid ${c.border.light}` }}>
                  {table.rows.length} {noun}
                </th>
                {pf.perStrat.map((s) => (
                  <th key={s.run.run_id} style={{ padding: "9px 10px", textAlign: "right", borderBottom: `2px solid ${c.border.light}` }}>
                    <StratChip sid={s.run.strategy_id} c={c} />
                  </th>
                ))}
                <th style={{ padding: "9px 10px", textAlign: "right", ...typography.label, color: c.text.primary, borderBottom: `2px solid ${c.border.light}` }}>Combined</th>
              </tr>
            </thead>
            <tbody>
              {score.map(([name, render]) => (
                <tr key={name} style={{ borderTop: `1px solid ${c.border.dark}` }}>
                  <td style={lab}>{name}</td>
                  {cols.map((x, i) => <td key={i} style={{ ...cell, ...(i === cols.length - 1 ? { fontWeight: 800 } : {}) }}>{render(x)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!isDte && (
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 8, fontSize: 11.5, color: c.text.muted }}>
          <span>Show</span>
          <Pills c={c} items={[["all", `All ${noun}`], ["red", "Red only"]]} value={show} onPick={setShow} testid="pf-period-show" />
          <span style={{ marginLeft: 8 }}>Order</span>
          <Pills c={c} items={[["old", "Oldest first"], ["new", "Newest first"], ["worst", "Worst first"]]} value={order} onPick={setOrder} testid="pf-period-order" />
          <span data-testid="pf-period-count" style={{ marginLeft: "auto", color: c.text.tertiary }}>{rows.length} of {table.rows.length} {noun}</span>
        </div>
      )}
      <div style={{ overflow: "auto", maxHeight: rows.length > 40 ? 620 : undefined, border: rows.length > 40 ? `1px solid ${c.border.dark}` : undefined, borderRadius: 6 }}>
        <table data-testid="pf-period-table" style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
          <thead>
            <tr>
              <th style={{ ...head, textAlign: "left", ...typography.label, color: c.text.muted }}>{PERIOD_UNITS.find(([k]) => k === unit)[1]}</th>
              {pf.perStrat.map((s) => <th key={s.run.run_id} style={head}><StratChip sid={s.run.strategy_id} c={c} /></th>)}
              <th style={{ ...head, ...typography.label, color: c.text.primary }}>Combined</th>
              {isDte && <><th style={{ ...head, ...typography.label, color: c.text.muted }}>Trades</th>
                <th style={{ ...head, ...typography.label, color: c.text.muted }}>Green trades</th>
                <th style={{ ...head, ...typography.label, color: c.text.muted }}>Days</th>
                <th style={{ ...head, ...typography.label, color: c.text.muted }}>Green days</th>
                <th style={{ ...head, ...typography.label, color: c.text.muted }}>Average a day</th></>}
            </tr>
          </thead>
          <tbody>
            {rows.map((m) => (
              <tr key={m.key} data-testid="pf-period-row" style={{ borderTop: `1px solid ${c.border.dark}` }}>
                <td style={lab}>{m.label}</td>
                {m.per.map((p, i) => (
                  <td key={i} style={{ ...cell, ...pnlStyle(p) }}>{m.n[i] === 0 ? <span style={{ color: c.text.muted }}>—</span> : money(p)}</td>
                ))}
                <td style={{ ...cell, fontWeight: 800, ...pnlStyle(m.total) }}>{m.traded ? money(m.total) : <span style={{ color: c.text.muted }}>—</span>}</td>
                {isDte && <>
                  <td style={cell}>{m.n.reduce((a, b) => a + b, 0)}</td>
                  <td style={cell}>{m.n.some((x) => x > 0) ? `${((m.greenTrades / m.n.reduce((a, b) => a + b, 0)) * 100).toFixed(0)}%` : "—"}</td>
                  <td style={cell}>{m.days}</td>
                  <td style={cell}>{m.greenDays + m.redDays ? `${((m.greenDays / (m.greenDays + m.redDays)) * 100).toFixed(0)}%` : "—"}</td>
                  <td style={{ ...cell, ...pnlStyle(m.total) }}>{m.days ? money(Math.round(m.total / m.days)) : "—"}</td>
                </>}
              </tr>
            ))}
            {rows.length === 0 && (
              <tr><td colSpan={pf.perStrat.length + 2} style={{ padding: "24px 0", textAlign: "center", color: c.text.muted, fontSize: 12.5 }}>No red {noun}.</td></tr>
            )}
          </tbody>
        </table>
      </div>
      <div style={{ marginTop: spacing.md, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>
        {isDte
          ? <>DTE is the number of trading sessions from the day a trade was entered to its contract&apos;s expiry (0 = expiry day), the same figure as each
            run&apos;s own DTE breakdown, so it reads the same before and after expiry moved from Thursday to Tuesday. A trade is counted at the DTE it was
            entered and with what it booked when it closed. A day is a day on which a trade was entered at that DTE; its figure is the combined net of
            those trades.{rows.some((r) => r.key === DTE_UNKNOWN) ? " Unknown: trades whose contract expiry could not be placed on the trading calendar." : ""}</>
          : unit === "day"
            ? "A day here is a day on which at least one strategy entered a trade; a trade is counted on the day it was entered."   /* ── BOUGHT_DAY_20261229 ── */
            : `A trade is counted in the ${noun.replace(/s$/, "")} it ${unit === "fy" ? "closed, as for the tax" : "was entered"}. Where one strategy's red is covered by another's green the mix is working; a period with every column red is the risk that remains.`}
      </div>
    </Card>
  );
}

export function DrawdownsTab({ ui, pf }) {
  const { c, spacing, typography, pnlStyle, Card, KpiTile, fmtInr, money, StratChip } = ui;
  const dd = useMemo(() => drawdownEpisodes(pf, 10), [pf]);
  const win = useMemo(() => rollingWindows(pf.days), [pf]);
  const sk = useMemo(() => dayStreaks(pf.days), [pf]);
  const dOf = (ts) => dayLabel(istDayOf(ts));
  const th = (i) => ({ padding: "9px 10px", textAlign: i === 0 ? "left" : "right", ...typography.label, color: c.text.muted,
    borderBottom: `2px solid ${c.border.light}`, whiteSpace: "nowrap" });
  const td = { padding: "8px 10px", textAlign: "right", ...typography.mono, whiteSpace: "nowrap" };
  const days = (n) => (n == null ? "—" : `${n} day${n === 1 ? "" : "s"}`);
  const L = dd.longest;
  return (
    <>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: spacing.md, marginBottom: spacing.lg }}>
        <KpiTile label="Deepest fall" value={fmtInr(pf.combinedMaxDD)} bad
          sub={dd.episodes[0] ? `${dOf(dd.episodes[0].peakTs)} → ${dOf(dd.episodes[0].troughTs)}` : "no fall"} />
        <KpiTile label="Longest below a high" value={L ? days(L.daysUnder) : "—"} bad={!!L && L.daysUnder > 90}
          sub={L ? `${dOf(L.peakTs)} → ${L.ongoing ? "not back yet" : dOf(L.recoverTs)}` : ""} />
        <KpiTile label="At the end of the run" value={dd.currentDD > 0 ? `−${fmtInr(dd.currentDD)}` : "At a high"}
          good={!(dd.currentDD > 0)} bad={dd.currentDD > 0}
          sub={dd.currentDD > 0 && dd.currentSince ? `below the high of ${dOf(dd.currentSince)}` : "the curve ends on its high"} />
        <KpiTile label="Typical time below a high" value={dd.typicalUnder == null ? "—" : days(dd.typicalUnder)}
          sub={`the middle one of the ${dd.episodes.length} deepest falls`} />
        <KpiTile label="Longest run of red days" value={sk.maxRed ? days(sk.maxRed) : "0"} bad={sk.maxRed >= 5}
          sub={sk.maxRed ? `${money(sk.maxRedSum)} · ${dayLabel(sk.redFrom)} → ${dayLabel(sk.redTo)}` : ""} />
        <KpiTile label="Average green ÷ red day" value={sk.payoff == null ? "—" : sk.payoff.toFixed(2)}
          good={sk.payoff != null && sk.payoff >= 1} bad={sk.payoff != null && sk.payoff < 1}
          sub={sk.avgGreen != null && sk.avgRed != null ? `${money(Math.round(sk.avgGreen))} vs ${money(Math.round(sk.avgRed))}` : ""} />
      </div>

      <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.lg, overflowX: "auto" }}>
        <div style={{ ...typography.label, color: c.text.muted, marginBottom: spacing.md }}>The {dd.episodes.length} deepest falls of the combined curve</div>
        <table data-testid="pf-dd-table" style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
          <thead style={{ background: c.bg.tertiary }}>
            <tr>
              {["#", "From the high of", "Low on", "Depth", "Days to the low", "Days back to a high", "Days below the high"].map((h, i) => <th key={h} style={th(i)}>{h}</th>)}
              {pf.perStrat.map((s) => <th key={s.run.run_id} style={th(1)}><StratChip sid={s.run.strategy_id} c={c} /></th>)}
            </tr>
          </thead>
          <tbody>
            {dd.episodes.map((e, i) => (
              <tr key={`${e.peakTs}-${e.troughTs}`} data-testid="pf-dd-row" style={{ borderTop: `1px solid ${c.border.dark}` }}>
                <td style={{ ...td, textAlign: "left", color: c.text.muted }}>{i + 1}</td>
                <td style={td}>{e.fromStart ? "the start" : dOf(e.peakTs)}</td>
                <td style={td}>{dOf(e.troughTs)}</td>
                <td style={{ ...td, color: c.loss, fontWeight: 700 }}>{fmtInr(e.depth)}</td>
                <td style={td}>{days(e.daysToLow)}</td>
                <td style={{ ...td, color: e.ongoing ? c.warning : undefined }}>{e.ongoing ? "not yet" : days(e.daysToRecover)}</td>
                <td style={td}>{days(e.daysUnder)}{e.ongoing ? "+" : ""}</td>
                {e.per.map((p, j) => <td key={j} style={{ ...td, ...pnlStyle(p) }}>{money(p)}</td>)}
              </tr>
            ))}
            {dd.episodes.length === 0 && (
              <tr><td colSpan={7 + pf.perStrat.length} style={{ padding: "24px 0", textAlign: "center", color: c.text.muted, fontSize: 12.5 }}>The combined curve never fell from a high.</td></tr>
            )}
          </tbody>
        </table>
        <div style={{ marginTop: spacing.md, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>
          A fall starts when the combined curve drops below its high and ends when it makes a new one. The strategy columns are each
          strategy's net from the high to the low: the most negative dug the hole, a positive one was cushioning it. Days are calendar days.
        </div>
      </Card>

      <Card elevated style={{ padding: spacing.lg, overflowX: "auto" }}>
        <div style={{ ...typography.label, color: c.text.muted, marginBottom: spacing.md }}>If you had started on the worst day — any stretch of</div>
        <table data-testid="pf-window-table" style={{ width: "100%", borderCollapse: "collapse", ...typography.bodyMedium }}>
          <thead style={{ background: c.bg.tertiary }}>
            <tr>{["Stretch", "Worst", "When", "Middle", "Best", "Stretches in profit"].map((h, i) => <th key={h} style={th(i)}>{h}</th>)}</tr>
          </thead>
          <tbody>
            {win.map((w) => (
              <tr key={w.span} data-testid="pf-window-row" style={{ borderTop: `1px solid ${c.border.dark}` }}>
                <td style={{ ...td, textAlign: "left", fontFamily: "inherit", color: c.text.secondary }}>{w.label}</td>
                {w.count ? <>
                  <td style={{ ...td, fontWeight: 700, ...pnlStyle(w.worst.v) }}>{money(w.worst.v)}</td>
                  <td style={{ ...td, color: c.text.tertiary, fontSize: 11 }}>{dayLabel(w.worst.from)} → {dayLabel(w.worst.to)}</td>
                  <td style={{ ...td, ...pnlStyle(w.median) }}>{money(w.median)}</td>
                  <td style={{ ...td, ...pnlStyle(w.best.v) }}>{money(w.best.v)}</td>
                  <td style={td}>{pct0(w.pctPositive)}</td>
                </> : <td colSpan={5} style={{ ...td, color: c.text.muted }}>the run is shorter than this</td>}
              </tr>
            ))}
          </tbody>
        </table>
        <div style={{ marginTop: spacing.md, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>
          Every stretch of that many calendar days in a row inside the run (one starting each day). A trade counts on the day it was entered.
          Worst is what the unluckiest start would have shown after that long; "in profit" is how often a start ended the stretch above ₹0.
        </div>
      </Card>
    </>
  );
}
