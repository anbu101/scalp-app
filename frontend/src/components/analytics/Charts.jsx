// frontend/src/components/analytics/Charts.jsx — ── UI_TRADES_20261225 ── (TD-359, finding 33) the Equity curve, Breakdown and Monthly tabs of
// Analytics. The curve fills its card in every window, the weekdays stand in their own order, and a month's money is text on a quiet tile
// (before: green on green, red on red), so it can be read in every theme.
import React, { useMemo } from "react";
import { colors } from "../../tokens";
import { Empty, Money, cardStyle } from "../kit/ui";
import { count, fmtDay, fmtMoney, fmtPct, fmtTime, fmtWhen } from "../kit/format";
import { breakdownBy, bySide, figures, moneyCurve, monthsOf } from "../trades/groupTrades";
import { WEEKDAYS, istDay, weekdayOf } from "../trades/period";
import MoneyCurve, { LostWon } from "../trades/MoneyCurve";
import { whole } from "../trades/TradeList";

const Nothing = ({ on }) => <Empty title={`No closed trades${on}`} text="Choose other dates or other strategies above." />;
const small = { fontSize: 12, lineHeight: "18px", color: colors.text.tertiary };
const pad = (mob) => ({ ...cardStyle, padding: mob ? "13px 14px" : "16px 18px", minWidth: 0 });

/** trades: whole trades of the chosen dates (groupTrades); on: " today", " this week" … */
export function EquityTab({ trades, on, mob }) {
  const c = useMemo(() => moneyCurve(trades), [trades]), f = useMemo(() => figures(trades, {}), [trades]);
  if (!c.points.length) return <Nothing on={on} />;
  const oneDay = istDay(c.points[0].ts) === istDay(c.points[c.points.length - 1].ts);
  const facts = [["Before charges", <Money v={c.value} />], ["After charges", <Money v={f.closed} />], ["Largest fall", c.fall ? <><Money v={-c.fall} />{c.days ? `, ${count(c.days, "day")} to get back` : ""}</> : "—"]];
  return (
    <section data-testid="equity" style={pad(mob)}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "4px 28px", alignItems: "baseline", marginBottom: 10 }}>
        <h2 style={{ margin: 0, fontSize: 15, fontWeight: 600, marginRight: "auto" }}>Equity curve</h2>
        {facts.map(([k, v]) => <span key={k} style={{ fontSize: 13, color: colors.text.tertiary, whiteSpace: "nowrap" }}>{k} <span style={{ color: colors.text.secondary, fontWeight: 600 }}>{v}</span></span>)}
      </div>
      <MoneyCurve points={c.points} height={mob ? 220 : 320} falls labelOf={oneDay ? fmtTime : (ts) => fmtDay(ts, { weekday: false })} titleOf={fmtWhen} />
      <div style={{ ...small, marginTop: 8 }}>Every closed leg one after the other, in the order they closed, before charges. Red marks the stretches below the highest point so far.</div>
    </section>
  );
}

function Panel({ title, note, items, top, unit, mob }) {
  const [up, down] = unit === "leg" ? ["up", "down"] : ["won", "lost"];
  return (
    <section style={pad(mob)}>
      <h2 style={{ margin: 0, fontSize: 15, fontWeight: 600 }}>{title}</h2>
      <div style={{ ...small, marginBottom: 6 }}>{note}</div>
      {items.map((x) => (
        <div key={x.name} data-row={x.name} style={{ padding: "9px 0 11px", borderTop: `1px solid ${colors.border.dark}` }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 10, fontSize: 14, fontWeight: 600, ...(x.trades ? null : { color: colors.text.tertiary, fontWeight: 400 }) }}>{x.name}{x.trades ? <Money v={x.profit + x.loss} /> : <span style={{ fontSize: 13 }}>no trades</span>}</div>
          {x.trades > 0 && <>
            <div style={{ fontSize: 12, lineHeight: "18px", color: colors.text.tertiary, marginBottom: 6 }}>{count(x.trades, unit)}, {x.hits} {up}, {x.misses} {down} · {fmtPct((x.hits / x.trades) * 100)}</div>
            <LostWon lost={-x.loss} won={x.profit} top={top} height={10} />
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, lineHeight: "18px", marginTop: 3 }}><Money v={x.loss} /><Money v={x.profit} /></div></>}
        </div>
      ))}
    </section>
  );
}

const DAYS = WEEKDAYS.slice(0, 5);
export function BreakdownTab({ trades, on, mob }) {
  const [days, roots, sides] = useMemo(() => {
    const d = breakdownBy(trades, (t) => weekdayOf(t.closedTs), WEEKDAYS), none = (name) => ({ name, trades: 0, hits: 0, misses: 0, profit: 0, loss: 0 });
    return [[...DAYS.map((k) => d.find((x) => x.name === k) || none(k)), ...d.filter((x) => !DAYS.includes(x.name))],   // a Saturday or a Sunday only when there was a session
      breakdownBy(trades, (t) => t.root || "Other"), bySide(trades)];
  }, [trades]);
  if (!roots.length && !sides.length) return <Nothing on={on} />;
  const rest = figures(trades, {}).closed - roots.reduce((a, x) => a + x.profit + x.loss, 0);   // money of legs whose trade is open or closed on another day
  const top = Math.max(1, ...[...days, ...roots, ...sides].flatMap((x) => [x.profit, -x.loss]));   // one scale for the three, so their bars can be compared
  return (
    <div data-testid="breakdown" style={{ display: "grid", gridTemplateColumns: mob ? "minmax(0, 1fr)" : "repeat(3, minmax(0, 1fr))", gap: 12, alignItems: "start" }}>
      <Panel mob={mob} title="Weekdays" note="Whole trades, after charges, on the day the last leg closed" items={days} top={top} unit="trade" />
      <Panel mob={mob} title="Instruments" note="Whole trades, after charges" items={roots} top={top} unit="trade" />
      <Panel mob={mob} title="Calls and puts" note="Leg by leg, before charges" items={sides} top={top} unit="leg" />
      {Math.abs(rest) > 1 && <div style={{ ...small, gridColumn: "1 / -1" }}>Weekdays and Instruments count a trade with all its legs once the last one has closed. {whole(fmtMoney(rest))} of “Closed{on}” above belongs to trades that are still open or closed over several days.</div>}
    </div>
  );
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
export function MonthlyTab({ trades, on, mob }) {
  const months = useMemo(() => monthsOf(trades, (ts) => istDay(ts).slice(0, 7)), [trades]);
  if (!months.length) return <Nothing on={on} />;
  const top = Math.max(1, ...months.map((m) => Math.abs(m.pnl)));
  return (
    <section data-testid="monthly" style={pad(mob)}>
      <h2 style={{ margin: 0, fontSize: 15, fontWeight: 600 }}>Month by month</h2>
      <div style={{ ...small, marginBottom: 12 }}>Money before charges, in the month the legs closed. A trade counts in the month its last leg closed.</div>
      <div style={{ display: "grid", gridTemplateColumns: `repeat(auto-fill, minmax(${mob ? 140 : 170}px, 1fr))`, gap: 10 }}>
        {months.map((m) => (
          <div key={m.month} data-month={m.month} style={{ border: `1px solid ${colors.border.light}`, borderRadius: 10, padding: "11px 13px 12px" }}>
            <div style={{ fontSize: 13, color: colors.text.secondary }}>{MONTHS[Number(m.month.slice(5)) - 1]} {m.month.slice(0, 4)}</div>
            <div style={{ fontSize: 18, lineHeight: "26px", fontWeight: 700 }}><Money v={m.pnl} /></div>
            <div style={{ fontSize: 12, lineHeight: "18px", color: colors.text.tertiary }}>after charges {whole(fmtMoney(m.pnl - m.charges))}<br />{count(m.trades, "trade")}{m.trades ? `, ${fmtPct((m.won / m.trades) * 100, { dp: 0 })} won` : ""}</div>
            <div style={{ height: 4, marginTop: 8, borderRadius: 2, background: colors.border.light }}><div style={{ height: 4, borderRadius: 2, width: `${(Math.abs(m.pnl) / top) * 100}%`, background: m.pnl < 0 ? colors.loss : colors.profit }} /></div>
          </div>
        ))}
      </div>
    </section>
  );
}
