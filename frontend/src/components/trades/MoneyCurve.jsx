// frontend/src/components/trades/MoneyCurve.jsx — ── UI_TRADES_20261225 ── (TD-359, finding 33) the money of the chosen trades as one line. It
// measures its own width when it is drawn, so it fills the card in every window; before, the width was read once, while the tab was closed.
import React, { useLayoutEffect, useRef, useState } from "react";
import { colors, alpha } from "../../tokens";
import { fmtMoney } from "../kit/format";

/** clean steps between lo and hi: 1, 2, 2.5 or 5 times a power of ten */
export function steps(lo, hi, want = 4) {
  if (!(hi - lo >= want)) return [0];
  const raw = (hi - lo) / want, p = 10 ** Math.floor(Math.log10(raw)), by = [1, 2, 2.5, 5, 10].map((m) => m * p).find((s) => s >= raw), out = [];
  for (let v = Math.ceil(lo / by) * by; v <= hi; v += by) out.push(Math.round(v));
  return out;
}
/** "₹50,000", "₹1.5L", "−₹2L", "₹1.2Cr" */
export function shortMoney(v) {
  const a = Math.abs(v), [n, unit] = a >= 1e7 ? [a / 1e7, "Cr"] : a >= 1e5 ? [a / 1e5, "L"] : [0, ""];
  return unit ? `${v < 0 ? "\u2212" : ""}₹${Number(n.toFixed(2))}${unit}` : fmtMoney(v, { sign: false });
}

/** money lost and won as two bars from one middle line; top: the amount that fills a half */
export function LostWon({ lost, won, top, width = "100%", height = 8 }) {
  const part = (v) => `${(Math.min(v, top) / (top || 1)) * 100}%`;
  return (
    <span aria-hidden="true" style={{ display: "inline-flex", width, height, verticalAlign: "middle" }}>
      <span style={{ flex: 1, display: "flex", justifyContent: "flex-end", borderRight: `1px solid ${colors.border.medium}` }}><span style={{ width: part(lost), background: colors.loss, borderRadius: "4px 0 0 4px" }} /></span>
      <span style={{ flex: 1, display: "flex" }}><span style={{ width: part(won), background: colors.profit, borderRadius: "0 4px 4px 0" }} /></span>
    </span>
  );
}

/** points: [{ ts, value }] in order, one step each. labelOf(ts): the text under the line, written where it changes; titleOf(ts): the text of a point.
 *  falls: a light red area wherever the line stands below its highest point so far */
export default function MoneyCurve({ points, height = 260, labelOf, titleOf = labelOf, falls, ...rest }) {
  const box = useRef(null), [w, setW] = useState(0);
  useLayoutEffect(() => {
    const read = () => setW(Math.floor(box.current?.clientWidth || 0)), ro = new ResizeObserver(read);
    read();
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  const vals = points.map((p) => p.value), lowest = vals.reduce((a, b) => Math.min(a, b), Infinity), highest = vals.reduce((a, b) => Math.max(a, b), -Infinity);
  const lo = Math.min(0, lowest), hi = Math.max(0, highest), ys = steps(lo, hi), span = hi - lo || 1;
  const left = 12 + 7 * Math.max(...ys.map((v) => shortMoney(v).length)), top = 12, plotW = Math.max(1, w - left - 14), plotH = height - top - 28, last = points.length - 1;
  const x = (i) => left + (last ? (i / last) * plotW : plotW), y = (v) => top + (1 - (v - lo) / span) * plotH;
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(p.value).toFixed(1)}`).join(""), tone = vals[last] < 0 ? colors.loss : colors.profit;
  let high = 0;
  const below = falls && last > 0 && `${vals.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(high = Math.max(high, v)).toFixed(1)}`).join("")}${vals.map((_, i) => `L${x(last - i).toFixed(1)} ${y(vals[last - i]).toFixed(1)}`).join("")}Z`;
  const marks = [];                                   // a label where the day (or the minute) changes, never closer than the text is wide
  let seen = "", free = -Infinity;
  points.forEach((p, i) => { const text = labelOf(p.ts), wide = text.length * 6.2; if (text !== seen && x(i) >= free && x(i) + wide <= w) { marks.push([x(i), text]); free = x(i) + wide + 22; } seen = text; });
  const spots = [...new Set([vals.indexOf(highest), vals.indexOf(lowest), last])], every = Math.max(1, Math.ceil(points.length / Math.max(1, plotW / 3)));
  const small = { fontSize: 11, fill: colors.text.tertiary, fontFamily: "var(--c-font-ui)", style: { fontVariantNumeric: "tabular-nums" } };
  return (
    <div ref={box} {...rest} style={{ width: "100%", height, minWidth: 0 }}>
      {w > 0 && points.length > 0 && (
        <svg width={w} height={height} style={{ display: "block" }}>
          {ys.map((v) => <g key={v}><line x1={left} x2={left + plotW} y1={y(v)} y2={y(v)} stroke={v ? colors.border.dark : colors.border.medium} /><text x={left - 8} y={y(v) + 4} textAnchor="end" {...small}>{shortMoney(v)}</text></g>)}
          {marks.map(([at, text]) => <text key={at} x={at} y={height - 8} {...small}>{text}</text>)}
          {last > 0 && <path d={`${line}L${x(last).toFixed(1)} ${y(0).toFixed(1)}L${left} ${y(0).toFixed(1)}Z`} fill={alpha(tone, 10)} />}
          {below && <path d={below} fill={alpha(colors.loss, 12)} />}
          <path d={line} fill="none" stroke={tone} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          {spots.map((i) => <circle key={i} cx={x(i)} cy={y(vals[i])} r={4} fill={vals[i] < 0 ? colors.loss : colors.profit} stroke={colors.bg.secondary} strokeWidth={2} />)}
          {points.map((p, i) => (i % every && i !== last ? null : <rect key={i} x={x(i) - (plotW / Math.max(1, last)) * every / 2} y={0} width={Math.max(1, (plotW / Math.max(1, last)) * every)} height={height} fill="transparent"><title>{`${titleOf(p.ts)}: ${fmtMoney(p.value)}`}</title></rect>))}
        </svg>
      )}
    </div>
  );
}
