// frontend/src/components/kit/ui.jsx — ── UI_SAY_IT_20261225 ── (TD-356)
// The small shared kit: one look for money, LIVE / PAPER, buttons, message lines and questions on every page.
// Rules: only theme colours, and alpha() to lighten one; green and red are for money (red also for a button that closes
// or stops something); amber = needs you; LIVE is a solid light chip, PAPER a quiet outline.
import { useCallback, useEffect, useRef, useState } from "react";
import { colors, alpha } from "../../tokens";
import { useIsMobile } from "../../hooks/useIsMobile";   // ── UI_FIT_20261225 ── (TD-357)
import { fmtMoney, toneOf } from "./format";

const NUM = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" };

/** An amount in one piece: the minus never parts from its figure at the end of a line. */
export function Money({ v, sign = true, dp = 0, plain = false, style, ...rest }) {
  return <span {...rest} style={{ ...NUM, fontWeight: 600, color: plain ? "inherit" : toneOf(v), ...style }}>{fmtMoney(v, { sign, dp })}</span>;
}

export function ModeTag({ mode, size = 11, style }) {
  if (mode !== "LIVE" && mode !== "PAPER") return null;
  const live = mode === "LIVE";
  return (
    <span data-mode={mode} style={{ display: "inline-block", fontSize: size, fontWeight: 700, letterSpacing: "0.06em", lineHeight: 1.5, padding: "0 7px", borderRadius: 5, whiteSpace: "nowrap",
      background: live ? colors.text.primary : "transparent", color: live ? colors.bg.primary : colors.text.tertiary, border: `1px solid ${live ? colors.text.primary : colors.border.light}`, ...style }}>{mode}</span>
  );
}

const KIND = {
  primary: { background: colors.primary, color: colors.onPrimary, borderColor: colors.primary },   // ── UI_FIT_20261225 ── (TD-357) onPrimary
  quiet: { background: "transparent", color: colors.text.primary, borderColor: colors.border.light },
  danger: { background: "transparent", color: colors.loss, borderColor: colors.loss },
  warn: { background: colors.warning, color: "var(--c-on-warning, #1a1204)", borderColor: colors.warning },
};
export function Button({ kind = "quiet", busy = false, disabled = false, big = false, style, children, ...rest }) {
  const off = disabled || busy;
  return (
    <button type="button" {...rest} disabled={off} style={{ font: "inherit", fontSize: 13, fontWeight: 600, lineHeight: "18px", minHeight: big ? 44 : 34, padding: "0 14px", borderRadius: 8, border: "1px solid",
      whiteSpace: "nowrap", cursor: busy ? "progress" : off ? "default" : "pointer", opacity: off ? 0.55 : 1, ...KIND[kind], ...style }}>{children}</button>
  );
}

/** One line that says what is off, with the one button that fixes it. tone: "bad" red, "warn" amber, "info" quiet. */
export function Notice({ tone = "warn", title, text, action, onAction, busy = false, compact = false, style, children, ...rest }) {
  const c = tone === "bad" ? colors.loss : tone === "info" ? colors.border.medium : colors.warning;
  return (
    <div data-notice={tone} {...rest} style={{ display: "flex", alignItems: "center", gap: compact ? "10px 12px" : "8px 14px", flexWrap: "wrap", padding: compact ? "12px 14px" : "10px 16px",
      borderRadius: 12, background: alpha(c, 12), border: `1px solid ${alpha(c, 55)}`, ...style }}>
      <span style={{ display: "flex", alignItems: "baseline", gap: 12, flex: "1 1 260px", minWidth: 0 }}>
        <span aria-hidden="true" style={{ width: 9, height: 9, borderRadius: 5, background: c, flexShrink: 0 }} />
        <span style={{ minWidth: 0, fontSize: 14, lineHeight: "20px", color: colors.text.secondary, overflowWrap: "anywhere" }}><b style={{ fontWeight: 700, color: colors.text.primary }}>{title}</b>{text ? <> {text}</> : null}</span>
      </span>
      {children}
      {action ? <Button kind={tone === "info" ? "quiet" : "warn"} big={compact} busy={busy} onClick={onAction} style={compact ? { flex: "1 1 100%" } : null}>{action}</Button> : null}
    </div>
  );
}

export function Segmented({ options, value, onChange, label, big = false, style }) {
  return (
    <div role="group" aria-label={label} style={{ display: "inline-flex", flexWrap: "wrap", padding: 3, borderRadius: 9, background: colors.bg.tertiary, gap: 2, maxWidth: "100%", boxSizing: "border-box", ...style }}>
      {options.map(([v, text]) => (
        <button key={v} type="button" data-value={v} aria-pressed={v === value} onClick={() => onChange(v)} style={{ font: "inherit", fontSize: 13, fontWeight: 600, border: 0, borderRadius: 7, padding: "0 13px",
          minHeight: big ? 44 : 30, cursor: "pointer", whiteSpace: "nowrap", background: v === value ? colors.bg.primary : "transparent", color: v === value ? colors.text.primary : colors.text.tertiary }}>{text}</button>
      ))}
    </div>
  );
}

export const cardStyle = { background: colors.bg.secondary, border: `1px solid ${colors.border.light}`, borderRadius: 14 };
export function Card({ style, children, ...rest }) { return <section {...rest} style={{ ...cardStyle, padding: "16px 18px", ...style }}>{children}</section>; }

/** An empty list says why it is empty and what to do next. */
export function Empty({ title, text, style, children }) {
  return (
    <div style={{ padding: "26px 18px", textAlign: "center", border: `1px dashed ${colors.border.light}`, borderRadius: 14, fontSize: 14, lineHeight: "21px", color: colors.text.tertiary, ...style }}>
      <div style={{ fontWeight: 600, color: colors.text.secondary }}>{title}</div>{text}{children}
    </div>
  );
}

const clampPct = (p) => Math.max(0, Math.min(100, Number(p) || 0));

/** The trade progress bar of Velvet and Timberwolf: what it measures on the left, where it ends on the right, how far it has come below. */
export function ProgressBar({ left, end, pct, tone = "good", note, style }) {
  const c = tone === "good" ? colors.profit : colors.loss;
  return (
    <div data-progress={Math.round(clampPct(pct))} style={{ fontVariantNumeric: "tabular-nums", minWidth: 0, ...style }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, fontSize: 13, lineHeight: "18px", marginBottom: 5 }}>
        <span style={{ color: colors.text.tertiary, minWidth: 0 }}>{left}</span><span style={{ color: c, fontWeight: 600, whiteSpace: "nowrap" }}>{end}</span>
      </div>
      <div style={{ height: 8, borderRadius: 4, background: colors.bg.tertiary, overflow: "hidden" }}><div style={{ height: "100%", width: `${clampPct(pct)}%`, borderRadius: 4, background: c }} /></div>
      {note ? <div style={{ fontSize: 13, lineHeight: "18px", color: colors.text.secondary, marginTop: 5 }}>{note}</div> : null}
    </div>
  );
}
/** The same bar for one leg in a table row. */
export function MiniBar({ pct, tone = "bad", width = 110 }) {
  return (
    <span data-progress={Math.round(clampPct(pct))} style={{ display: "inline-flex", alignItems: "center", gap: 10, ...NUM }}>
      <span style={{ width, height: 6, borderRadius: 3, background: colors.bg.tertiary, overflow: "hidden", display: "inline-block" }}>
        <span style={{ display: "block", height: "100%", width: `${clampPct(pct)}%`, background: tone === "good" ? colors.profit : colors.loss, borderRadius: 3 }} /></span>
      <span style={{ minWidth: 34, textAlign: "right" }}>{Math.round(clampPct(pct))}%</span>
    </span>
  );
}

/* A question in the app's own window. The browser's confirm() is never shown in the Mac app and counts as "no" there.
     const { ask, dialog } = useAsk();                       // render {dialog} once on the page
     const a = await ask({ title: "Turn the relay off?", text: "…", buttons: [["Turn it off", "off", "danger"]] });
   answers the value of the pressed button; Cancel, Escape and a click beside the window answer null. */
export function useAsk() {
  const [q, setQ] = useState(null);
  const open = useRef(null);
  const ask = useCallback((question) => {
    open.current?.(null);   // one question at a time: a newer one answers the older with "Cancel"
    return new Promise((resolve) => {
      const answer = (v) => { if (open.current !== answer) return; open.current = null; setQ(null); resolve(v); };
      open.current = answer;
      setQ({ ...question, answer });
    });
  }, []);
  useEffect(() => () => { open.current?.(null); }, []);
  return { ask, dialog: q ? <AskDialog {...q} /> : null };
}
function AskDialog({ title, text, buttons = [], cancel = "Cancel", answer }) {
  const phone = useIsMobile();   // ── UI_FIT_20261225 ── (TD-357) a finger needs 44 px; one under the other, the main answer first
  useEffect(() => {
    const esc = (e) => { if (e.key === "Escape") answer(null); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [answer]);
  return (
    <div role="dialog" aria-modal="true" aria-label={title} data-testid="ask" onClick={(e) => e.target === e.currentTarget && answer(null)}
      style={{ position: "fixed", inset: 0, zIndex: 10000, background: alpha("#000000", 60), display: "flex", alignItems: "center", justifyContent: "center", padding: 16 }}>
      <div style={{ width: "100%", maxWidth: 440, maxHeight: "100%", overflowY: "auto", boxSizing: "border-box", background: colors.bg.secondary, border: `1px solid ${colors.border.medium}`, borderRadius: 14, padding: 20,
        color: colors.text.primary, boxShadow: "0 12px 40px rgba(0,0,0,0.45)" }}>
        <h3 style={{ margin: 0, fontSize: 17, fontWeight: 700, lineHeight: 1.35 }}>{title}</h3>
        {text ? <div style={{ fontSize: 14, lineHeight: "21px", color: colors.text.secondary, marginTop: 10, whiteSpace: "pre-line" }}>{text}</div> : null}
        <div style={{ display: "flex", gap: 8, marginTop: 18, ...(phone ? { flexDirection: "column-reverse" } : { justifyContent: "flex-end", flexWrap: "wrap" }) }}>
          <Button autoFocus big={phone} onClick={() => answer(null)} data-testid="ask-cancel">{cancel}</Button>
          {buttons.map(([label, value, kind = "primary"]) => <Button key={label} kind={kind} big={phone} onClick={() => answer(value)} data-testid={`ask-${value}`}>{label}</Button>)}
        </div>
      </div>
    </div>
  );
}
