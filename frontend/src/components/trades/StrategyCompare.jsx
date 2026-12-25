// frontend/src/components/trades/StrategyCompare.jsx — ── UI_TRADES_20261225 ── (TD-359) several strategies side by side, shown on Trades as soon
// as two or more are chosen (before: TRADES_MULTI_STRAT_20261011 in the page). Money after charges; "Together" is the whole book, so its largest
// fall is not the sum of the falls.
import React, { useMemo } from "react";
import { colors } from "../../tokens";
import { stratColor } from "../../strategies/displayNames";
import { Money, cardStyle } from "../kit/ui";
import { count, fmtDay, fmtMoney, fmtPct } from "../kit/format";
import { sideBySide } from "./groupTrades";
import { istDay } from "./period";
import MoneyCurve, { LostWon } from "./MoneyCurve";
import { whole } from "./TradeList";

export default function StrategyCompare({ trades, picked, nameOf, mob }) {
  const { rows, total, days } = useMemo(() => sideBySide(trades, picked, istDay), [trades, picked]);
  const top = Math.max(1, ...rows.map((r) => Math.abs(r.net))), points = useMemo(() => days.map((d) => ({ ts: Date.parse(`${d.day}T12:00:00+05:30`) / 1000, value: d.value })), [days]);
  const money = (v, r, plain) => (r.legs ? plain ? fmtMoney(v, { sign: false }) : <Money v={v} /> : "—"), fall = (r) => (r.fall > 0 ? <Money v={-r.fall} /> : "—");
  const name = (r) => (r === total ? <b>Together</b> : <span style={{ display: "inline-flex", alignItems: "center", gap: 8, fontWeight: 600 }}><span aria-hidden="true" style={{ width: 8, height: 8, borderRadius: 4, background: stratColor(r.sid) }} />{nameOf(r.sid).name}</span>);
  const closed = (r) => `${r.closed}${r.open ? `, ${r.open} open` : ""}`, rate = (r) => (r.winRate === null ? "—" : fmtPct(r.winRate));
  const cell = { padding: "8px 14px", fontSize: 13, whiteSpace: "nowrap", textAlign: "right", fontVariantNumeric: "tabular-nums", borderTop: `1px solid ${colors.border.dark}` }, th = { ...cell, fontSize: 12, fontWeight: 600, color: colors.text.tertiary, borderTop: 0 };
  return (
    <section data-testid="strat-breakdown" style={{ ...cardStyle, overflow: "hidden" }}>
      <div style={{ padding: "12px 14px 8px", fontSize: 14, fontWeight: 600 }}>Side by side<span style={{ fontSize: 12, fontWeight: 400, color: colors.text.tertiary }}> money after charges</span></div>
      {mob ? [...rows, total].map((r) => (
        <div key={r.sid || "all"} style={{ padding: "10px 14px", borderTop: `1px solid ${colors.border.dark}`, fontSize: 13, lineHeight: "19px", background: r === total ? colors.bg.tertiary : undefined }}>
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 14 }}>{name(r)}{money(r.net, r)}</div>
          <div style={{ color: colors.text.tertiary }}>{closed(r)} closed · {r.won} won, {r.lost} lost · {rate(r)}{r.legs ? <> · before {whole(fmtMoney(r.gross))} · charges {fmtMoney(r.charges, { sign: false })}</> : null}{r.fall > 0 ? <> · largest fall {fmtMoney(-r.fall)}</> : null}</div>
        </div>
      )) : (
        <div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead><tr>{["Strategy", "Closed", "Won and lost", "Win rate", "Before charges", "Charges", "After charges", "Largest fall", ""].map((h, i) => <th key={h || "bar"} style={{ ...th, ...(i ? null : { textAlign: "left" }) }}>{h}</th>)}</tr></thead>
          <tbody>{[...rows, total].map((r) => (
            <tr key={r.sid || "all"} style={r === total ? { background: colors.bg.tertiary } : undefined}>
              <td style={{ ...cell, textAlign: "left" }}>{name(r)}</td><td style={cell}>{closed(r)}</td><td style={cell}>{r.won} won, {r.lost} lost</td><td style={cell}>{rate(r)}</td><td style={cell}>{money(r.gross, r)}</td>
              <td style={{ ...cell, color: colors.text.tertiary }}>{money(r.charges, r, true)}</td><td style={cell}>{money(r.net, r)}</td><td style={cell}>{fall(r)}</td><td style={cell}>{r !== total && <LostWon width={120} top={top} lost={Math.max(0, -r.net)} won={Math.max(0, r.net)} />}</td>
            </tr>))}</tbody>
        </table></div>
      )}
      {points.length > 1 && <div style={{ padding: "10px 14px 6px", borderTop: `1px solid ${colors.border.dark}` }}>
        <div style={{ fontSize: 12, color: colors.text.tertiary }}>All of them together, after charges, by the day the legs closed · {count(points.length, "day")}</div>
        <MoneyCurve data-testid="strat-equity" points={points} height={150} labelOf={(ts) => fmtDay(ts, { weekday: false })} /></div>}
    </section>
  );
}
