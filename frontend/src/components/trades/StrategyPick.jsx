// frontend/src/components/trades/StrategyPick.jsx — ── UI_TRADES_20261225 ── (TD-359) the two lists that open under a button on Trades
// and Analytics: the strategies, and on a phone the periods.
import React, { useEffect, useRef, useState } from "react";
import { colors, alpha } from "../../tokens";
import { stratColor } from "../../strategies/displayNames";
import { Button } from "../kit/ui";

/** The arrow of a list or a row that opens, drawn as a shape: in the app's fonts the sign for it is a speck. to: "down", "right" or "up" */
export const Arrow = ({ to = "down", style }) => (
  <svg aria-hidden="true" width="11" height="11" viewBox="0 0 11 11" style={{ flexShrink: 0, color: colors.text.tertiary, transform: { right: "rotate(-90deg)", up: "rotate(180deg)" }[to], ...style }}>
    <path d="M2 3.8 5.5 7.3 9 3.8" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" /></svg>
);

/** A button with a list under it. A press beside it or Escape closes the list. wide: the list takes the width of the row (phone). */
export function Drop({ label, big, wide, width = 300, children, ...rest }) {
  const [open, setOpen] = useState(false), box = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (e.type === "keydown" ? e.key === "Escape" : !box.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", away);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", away); };
  }, [open]);
  return (
    <span ref={box} style={{ position: wide ? "static" : "relative", display: "inline-flex", minWidth: 0 }}>
      <Button big={big} aria-expanded={open} onClick={() => setOpen((v) => !v)} {...rest} style={{ minHeight: big ? 44 : 36, padding: big ? "0 12px" : "0 14px", overflow: "hidden", textOverflow: "ellipsis" }}>
        {label}<Arrow style={{ marginLeft: 6, verticalAlign: "-1px" }} /></Button>
      {open && (
        <div style={{ position: "absolute", top: "calc(100% + 6px)", left: 0, ...(wide ? { right: 0 } : { width }), zIndex: 40, maxHeight: "min(64vh, 480px)", overflowY: "auto", boxSizing: "border-box", padding: 6, borderRadius: 12,
          background: colors.bg.secondary, border: `1px solid ${colors.border.medium}`, boxShadow: "0 12px 32px rgba(0,0,0,0.35)" }}>{children(() => setOpen(false))}</div>
      )}
    </span>
  );
}

const line = (on, big) => ({ font: "inherit", fontSize: 14, fontWeight: on ? 700 : 500, textAlign: "left", display: "flex", alignItems: "center", gap: 8, flex: 1, minWidth: 0, minHeight: big ? 44 : 34, padding: "0 8px", border: 0, borderRadius: 7,
  cursor: "pointer", color: colors.text.primary, background: on ? alpha(colors.primary, 12) : "transparent" });

/** options: [[value, label]] */
export function OneOf({ options, value, onPick, big }) {
  return options.map(([v, label]) => <button key={v} type="button" data-value={v} aria-pressed={v === value} onClick={() => onPick(v)} style={{ ...line(v === value, big), width: "100%" }}>{label}</button>);
}

/** One strategy, several, or all of them. list and others: [{ sid, name, tag, count }]; others = switched off with nothing open and no trade today.
 *  A press on a name shows only that one; the box before it adds or takes away. */
export default function StrategyPick({ list, others = [], picked, onPick, total, big, wide }) {
  const has = new Set(picked), every = [...list, ...others], one = every.find((s) => has.has(s.sid));
  const [unfolded, setUnfolded] = useState(false), open = unfolded || others.some((s) => has.has(s.sid));
  const flip = (sid) => onPick(has.has(sid) ? picked.filter((x) => x !== sid) : [...picked, sid]);
  const offs = others.map((s) => s.sid), allOff = offs.length > 0 && picked.length === offs.length && offs.every((x) => has.has(x));
  const muted = { marginLeft: "auto", color: colors.text.tertiary, fontSize: 12, fontWeight: 500, fontVariantNumeric: "tabular-nums" };
  const row = (s, close) => (
    <div key={s.sid} style={{ display: "flex", alignItems: "center" }}>
      <label style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", width: big ? 44 : 32, minHeight: big ? 44 : 34, cursor: "pointer" }}>
        <input type="checkbox" data-strat-box={s.sid} aria-label={s.name} checked={has.has(s.sid)} onChange={() => flip(s.sid)} style={{ width: 16, height: 16, margin: 0, accentColor: colors.primary, cursor: "pointer" }} /></label>
      <button type="button" data-strat={s.sid} aria-pressed={has.has(s.sid)} onClick={() => { onPick([s.sid]); close(); }} style={line(has.has(s.sid), big)}>
        <span aria-hidden="true" style={{ width: 9, height: 9, borderRadius: 5, flexShrink: 0, background: stratColor(s.sid) }} />{s.name}{s.tag && <span style={{ color: colors.text.tertiary, fontSize: 12, fontWeight: 400 }}>{s.tag}</span>}
        {s.count != null && <span style={muted}>{s.count}</span>}</button>
    </div>
  );
  return (
    <Drop big={big} wide={wide} data-testid="strat-open" label={picked.length === 0 || !one ? "All strategies" : picked.length === 1 ? one.name : `${picked.length} strategies`}>
      {(close) => (
        <div data-testid="strat-tabs">
          <button type="button" data-strat="ALL" aria-pressed={picked.length === 0} onClick={() => { onPick([]); close(); }} style={{ ...line(picked.length === 0, big), width: "100%" }}>All strategies{total != null && <span style={muted}>{total}</span>}</button>
          {list.map((s) => row(s, close))}
          {others.length > 0 && (
            <button type="button" data-testid="strat-others" aria-expanded={open} onClick={() => setUnfolded(!open)} style={{ ...line(false, big), width: "100%", color: colors.text.secondary }}>
              <Arrow to={open ? "down" : "right"} />Others · {others.length}<span style={{ ...muted, marginLeft: 0, fontWeight: 400 }}>switched off</span>
              {others[0].count != null && <span style={muted}>{others.reduce((n, s) => n + s.count, 0)}</span>}</button>
          )}
          {others.length > 0 && open && (
            <div data-testid="strat-others-group" style={{ marginLeft: 12, borderLeft: `1px solid ${colors.border.light}` }}>
              <button type="button" data-testid="strat-others-all" aria-pressed={allOff} onClick={() => onPick(allOff ? [] : offs)} style={{ ...line(allOff, big), width: "100%" }}>All others</button>
              {others.map((s) => row(s, close))}
            </div>
          )}
        </div>
      )}
    </Drop>
  );
}
