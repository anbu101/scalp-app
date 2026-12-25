// frontend/src/components/settings/form.jsx — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22)
// What both Settings pages are drawn with: a row per setting (its name and what it does, then its field), the buttons for the
// mode, a strategy in the list, and the fold for what rarely changes. Looks only: what a form holds and sends is the pages' own.
import { useEffect, useRef, useState } from "react";
import { colors, alpha } from "../../tokens";
import { useIsMobile } from "../../hooks/useIsMobile";
import { ModeTag } from "../kit/ui";
import { Chevron } from "../OthersGroup";
import { UnsavedDot } from "./UnsavedBar";

/** A box to type or pick in: 36 px high, 44 px for a finger. */
export const fieldStyle = (isMobile, disabled) => ({
  boxSizing: "border-box", height: isMobile ? 44 : 36, padding: "0 10px", borderRadius: 7, outline: "none",
  border: `1px solid ${disabled ? colors.border.dark : colors.border.medium}`,
  background: disabled ? colors.bg.tertiary : colors.bg.input, color: disabled ? colors.text.muted : colors.text.primary,
  fontFamily: "inherit", fontSize: 14, fontVariantNumeric: "tabular-nums",
});

/** One setting: its name and what it does on the left, its field on the right; one under the other on a phone. */
export function Field({ label, helper, children, indent, error }) {
  const isMobile = useIsMobile();
  return (
    <div data-setting={label} style={{
      display: "flex", flexDirection: isMobile ? "column" : "row", alignItems: isMobile ? "stretch" : "center", gap: isMobile ? 8 : 16,
      padding: `10px 0 10px ${indent ? 16 : 0}px`, borderBottom: `1px solid ${error ? colors.warning : colors.border.dark}`,
    }}>
      <div style={{ flex: isMobile ? "none" : "1 1 260px", maxWidth: isMobile ? "none" : 460, minWidth: 0 }}>
        <div style={{ fontSize: 14, fontWeight: 600, lineHeight: "20px", color: colors.text.primary }}>{label}</div>
        {helper && <div style={{ fontSize: 13, lineHeight: 1.45, marginTop: 1, color: colors.text.secondary }}>{helper}</div>}
        {error && <div style={{ fontSize: 13, lineHeight: 1.45, marginTop: 3, color: colors.warning }}>{error}</div>}
      </div>
      <div style={{ flex: isMobile ? "none" : "1 1 240px", minWidth: 0 }}>{children}</div>
    </div>
  );
}

/** Settings that belong together. top: the block that is always open, without a heading of its own. */
export function Group({ title, children, highlight, top }) {
  return (
    <section style={{ marginBottom: top ? 14 : 22, breakInside: top ? "auto" : "avoid" }}>
      {!top && <h3 style={{ margin: 0, paddingBottom: 6, fontSize: 15, fontWeight: 700, lineHeight: "22px", color: colors.text.primary,
        borderBottom: `1px solid ${highlight ? colors.primary : colors.border.medium}` }}>{title}</h3>}
      {children}
    </section>
  );
}

/** Words that belong to a block and not to one field. */
export function Note({ children }) {
  return <div style={{ margin: "8px 0", fontSize: 13, lineHeight: 1.5, color: colors.text.secondary }}>{children}</div>;
}

/** The mode of a strategy, as on every page: LIVE and PAPER are the kit's tags, Off is grey. */
export function ModeState({ mode, size }) {
  if (!mode) return null;
  if (mode === "OFF") return <span style={{ fontSize: 12, lineHeight: "18px", color: colors.text.muted }}>Off</span>;
  return (
    <span style={{ display: "inline-flex", gap: 4 }}>
      {mode.includes("PAPER") && <ModeTag mode="PAPER" size={size} />}
      {mode.includes("LIVE") && <ModeTag mode="LIVE" size={size} />}
    </span>
  );
}

export const ALL_MODES = ["OFF", "PAPER", "LIVE", "PAPER_LIVE"];   // ── FLEET_MODES_20260923 ── every strategy
// the picked one looks like its tag: LIVE solid, PAPER an outline, off grey. Never green or red: those are money.
const PICKED = {
  OFF: { background: alpha(colors.text.muted, 35), color: colors.text.primary, border: "1px solid transparent" },
  PAPER: { background: colors.bg.primary, color: colors.text.primary, border: `1px solid ${colors.border.light}` },
  LIVE: { background: colors.text.primary, color: colors.bg.primary, border: `1px solid ${colors.text.primary}` },
};
export function ModeToggle({ value, onChange, modes = ALL_MODES }) {
  const isMobile = useIsMobile();
  return (
    <div data-testid="mode" style={{ display: "inline-flex", width: isMobile ? "100%" : "auto", boxSizing: "border-box", gap: 3, padding: 3, borderRadius: 9,
      background: colors.bg.tertiary, border: `1px solid ${colors.border.medium}` }}>
      {modes.map((m) => (
        <button key={m} type="button" data-value={m} aria-pressed={value === m} onClick={() => onChange(m)} style={{
          flex: isMobile ? "1 1 auto" : "none", minHeight: isMobile ? 44 : 32, padding: isMobile ? "0 4px" : "0 14px", borderRadius: 7,
          fontFamily: "inherit", fontSize: 13, fontWeight: 700, whiteSpace: "nowrap", cursor: "pointer",
          ...(value === m ? PICKED[m === "PAPER_LIVE" ? "LIVE" : m] : { background: "transparent", color: colors.text.tertiary, border: "1px solid transparent" }),
        }}>{m === "PAPER_LIVE" ? "PAPER + LIVE" : m}</button>
      ))}
    </div>
  );
}

/** One strategy (or the app's own settings) in the list on the left. mode = the saved one. */
export function RailItem({ name, sub, mode, color, active, dirty, ...rest }) {
  return (
    <button type="button" {...rest} aria-current={active ? "true" : undefined} style={{
      display: "flex", alignItems: "flex-start", gap: 10, width: "100%", minHeight: 44, padding: "8px 12px", borderRadius: 8, textAlign: "left",
      border: `1px solid ${active ? colors.border.light : "transparent"}`, background: active ? colors.bg.tertiary : "transparent",
      fontFamily: "inherit", cursor: "pointer",
    }}
      onMouseEnter={(e) => { if (!active) e.currentTarget.style.background = alpha(colors.bg.secondary, 50); }}
      onMouseLeave={(e) => { if (!active) e.currentTarget.style.background = "transparent"; }}>
      <span aria-hidden="true" style={{ width: 9, height: 9, borderRadius: 5, flexShrink: 0, marginTop: 6, background: color }} />
      <span style={{ minWidth: 0, flex: 1 }}>
        <span style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 14, fontWeight: 600, lineHeight: "20px", color: active ? colors.text.primary : colors.text.secondary }}>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{name}</span>
          {dirty && <UnsavedDot />}   {/* ── UI_SAY_IT_20261225 ── */}
        </span>
        {mode ? <ModeState mode={mode} /> : sub ? <span style={{ fontSize: 12, lineHeight: "18px", color: colors.text.muted }}>{sub}</span> : null}
      </span>
    </button>
  );
}

const MORE = "scalp.settings.moreOpen";   // one for every strategy
const wasOpen = () => { try { return localStorage.getItem(MORE) === "1"; } catch { return false; } };

/** The settings that rarely change. Closed until you open it, which the device remembers, or until something in it needs you.
    A real <details>: a search in the page opens it too. need: what needs you in it, "" = nothing; busy: the page is saving. */
export function More({ title = "More settings", need = "", busy, unsaved, children }) {
  const isMobile = useIsMobile();
  const inside = useRef(null);
  const [open, setOpen] = useState(() => !!need || wasOpen());
  const [count, setCount] = useState(0);
  useEffect(() => { if (need && !busy) setOpen(true); }, [need, busy]);   // busy: also after a save that was refused
  useEffect(() => { setCount(inside.current.querySelectorAll("[data-setting]").length); });
  return (
    <details data-testid="more-settings" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary onClick={() => { try { localStorage.setItem(MORE, open ? "0" : "1"); } catch { /* not remembered */ } }} style={{
        display: "flex", alignItems: "center", gap: 10, minHeight: isMobile ? 48 : 42, padding: "0 14px", borderRadius: 9, listStyle: "none", cursor: "pointer", userSelect: "none",
        background: colors.bg.tertiary, border: `1px solid ${colors.border.medium}`, fontSize: 14, fontWeight: 600, color: colors.text.primary }}>
        <Chevron open={open} size={13} />
        {title}
        {unsaved && !open && <UnsavedDot />}
        {count > 0 && <span style={{ marginLeft: "auto", fontSize: 13, fontWeight: 400, color: colors.text.tertiary }}>{count} setting{count > 1 ? "s" : ""}</span>}
      </summary>
      <div ref={inside} style={{ columns: "2 420px", columnGap: 32, paddingTop: 18 }}>{children}</div>
    </details>
  );
}
