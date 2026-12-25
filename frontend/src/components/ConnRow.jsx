// frontend/src/components/ConnRow.jsx — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 23)
// One line of the Connections page, drawn the same for every connection and switch: a dot, the name, what it is for, its state in
// words, one button, and a quiet link for the rare step ("Change the keys"). What belongs to it opens underneath.
// Dot: green = works, amber = needs you, grey = off or not used. Nothing here is red: red is for money and for buttons that close.
import { colors } from "../tokens";
import { useIsMobile } from "../hooks/useIsMobile";
import { Button, cardStyle } from "./kit/ui";

const DOT = { on: colors.success, you: colors.warning, off: colors.text.muted };
const LINES = { display: "grid", gap: 1, background: colors.border.dark };   // the gap is the line between two rows; a row that draws nothing leaves none

export function ConnGroup({ title, children }) {
  return (
    <section style={{ marginBottom: 26 }}>
      {title ? <h2 style={{ margin: "0 0 10px", fontSize: 15, fontWeight: 700, color: colors.text.secondary }}>{title}</h2> : null}
      <div style={{ ...cardStyle, ...LINES, overflow: "hidden" }}>{children}</div>
    </section>
  );
}
/** Several rows that belong to one part of the page and come from one component. */
export const ConnRows = ({ children, ...rest }) => <div {...rest} style={LINES}>{children}</div>;

/**
 * tone "on" | "you" | "off"; state = its word, detail = a small line under it; action = the button's text or a node of its own;
 * more = text of the quiet link (onMore); children = what opens underneath (shown when `open`).
 */
export default function ConnRow({ name, what, tone = "off", state, detail, action, kind = "quiet", onAction, busy = false, disabled = false, more, onMore, open = true, children, ...rest }) {
  const phone = useIsMobile(860);   // three columns need the room; below that the state stands beside the name and the buttons underneath
  const small = { fontSize: 13, lineHeight: "19px", color: colors.text.tertiary, overflowWrap: "anywhere" };
  const word = <span data-testid="conn-state" style={{ fontSize: 14, lineHeight: "21px", fontWeight: 600, color: tone === "you" ? colors.warning : tone === "off" ? colors.text.tertiary : colors.text.primary }}>{state}</span>;
  const buttons = more || action ? (
    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: phone ? "space-between" : "flex-end", gap: "6px 14px", paddingLeft: phone ? 21 : 0 }}>
      {more ? <button type="button" onClick={onMore} style={{ font: "inherit", fontSize: 13, padding: phone ? "12px 0" : "8px 0", border: 0, background: "transparent", color: colors.text.tertiary, cursor: "pointer",
        textDecoration: "underline", textUnderlineOffset: 3, whiteSpace: "nowrap" }}>{more}</button> : null}
      {typeof action === "string" ? <Button kind={kind} big={phone} busy={busy} disabled={disabled} onClick={onAction} style={phone ? { minWidth: 150 } : null}>{action}</Button> : action}
    </div>
  ) : null;
  return (
    <div {...rest} data-conn={name} data-tone={tone} style={{ background: colors.bg.secondary, padding: phone ? "14px" : "14px 18px", minWidth: 0 }}>
      <div style={{ display: "grid", gridTemplateColumns: phone ? "minmax(0,1fr)" : "minmax(0,1fr) 200px 250px", alignItems: "center", gap: phone ? 6 : 18 }}>
        <div style={{ display: "flex", gap: 12, minWidth: 0 }}>
          <span aria-hidden="true" style={{ width: 9, height: 9, borderRadius: 5, background: DOT[tone], flexShrink: 0, marginTop: 6 }} />
          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 14 }}>
              <span style={{ fontSize: 15, lineHeight: "21px", fontWeight: 600, color: colors.text.primary }}>{name}</span>{phone ? <span style={{ whiteSpace: "nowrap" }}>{word}</span> : null}
            </div>
            {what ? <div style={small}>{what}</div> : null}
            {phone && detail ? <div style={{ ...small, color: colors.text.secondary, marginTop: 2 }}>{detail}</div> : null}
          </div>
        </div>
        {phone ? null : <div style={{ minWidth: 0 }}>{word}{detail ? <div style={small}>{detail}</div> : null}</div>}
        {buttons}
      </div>
      {children && open ? <div style={{ marginTop: 14, paddingTop: 14, borderTop: `1px solid ${colors.border.dark}` }}>{children}</div> : null}
    </div>
  );
}

/** A labelled text field of the forms underneath a row. */
export function ConnField({ label, value, onChange, placeholder, type = "text", rows, disabled, hint }) {
  const style = { width: "100%", boxSizing: "border-box", padding: "9px 11px", minHeight: 38, borderRadius: 8, border: `1px solid ${colors.border.medium}`, background: colors.bg.input, color: disabled ? colors.text.muted : colors.text.primary,
    fontSize: 14, fontFamily: rows ? "var(--c-font-mono, monospace)" : "inherit", resize: "vertical" };
  const Field = rows ? "textarea" : "input";
  return (
    <label style={{ display: "block", marginBottom: 12, maxWidth: 520 }}>
      <span style={{ display: "block", fontSize: 13, color: colors.text.secondary, marginBottom: 4 }}>{label}</span>
      <Field {...(rows ? { rows } : { type })} value={value} placeholder={placeholder} disabled={disabled} autoComplete="off" spellCheck={false} onChange={(e) => onChange(e.target.value)} style={style} />
      {hint ? <span style={{ display: "block", fontSize: 12, lineHeight: "17px", color: colors.text.muted, marginTop: 4 }}>{hint}</span> : null}
    </label>
  );
}
export const ConnHint = ({ children, style }) => <p style={{ margin: "0 0 12px", fontSize: 13, lineHeight: "20px", color: colors.text.tertiary, maxWidth: 640, ...style }}>{children}</p>;
export const ConnButtons = ({ children }) => <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>{children}</div>;
