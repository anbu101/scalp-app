import { useState } from "react";
import { colors, spacing, alpha } from "../tokens";

// ── AUDIT_FIXES_20261224 ── (DEF-256) shown in place of a settings form whose stored values could not be
// read. The form would show the defaults, and saving those would replace what is stored.
export default function SettingsLoadFailed({ onRetry, unreadable }) {
  const [busy, setBusy] = useState(false);
  const retry = async () => {
    setBusy(true);
    try { await onRetry(); } finally { setBusy(false); }
  };
  return (
    <div data-testid="settings-load-failed" style={{
      display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap",
      padding: `${spacing.md}px ${spacing.lg}px`, borderRadius: 8,
      background: colors.warningBg, border: `1px solid ${alpha(colors.warning, 30)}`,
    }}>
      <div style={{ flex: "1 1 220px", minWidth: 0 }}>
        <div style={{ fontSize: 13, fontWeight: 600, color: colors.text.primary, lineHeight: 1.5 }}>
          Settings could not be loaded. Nothing has been changed.
        </div>
        {unreadable ? (
          <div style={{ fontSize: 12, color: colors.text.secondary, marginTop: 2, lineHeight: 1.5 }}>
            The saved settings file cannot be read. If Retry does not help, restore it from a backup.
          </div>
        ) : null}
      </div>
      <button onClick={retry} disabled={busy} style={{
        padding: "6px 18px", borderRadius: 5, border: "none", flexShrink: 0,
        background: busy ? colors.bg.tertiary : colors.primary, color: busy ? colors.text.muted : colors.onPrimary,   // ── UI_ONE_LOOK_20261225 ──
        fontSize: 12, fontWeight: 600, cursor: busy ? "not-allowed" : "pointer",
      }}>
        {busy ? "Loading…" : "Retry"}
      </button>
    </div>
  );
}
